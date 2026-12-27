"""Saklama süresi ve silme araçları (13.1). Saklama ve silme kuralları için kurulum belgesine bakın (istek üzerine paylaşılır).

İki ayrı iş:
- **Süre dolumu** (`purge_expired`): saklama süresini aşan mail içeriği, giden mail metinleri, görüşme ve kapanmış talep kayıtları silinir.
  Kayıtların kendisi (sayılar, durumlar, zaman damgaları) anonim istatistik olarak kalır. Açık talepler (kapanmamış) iş gereği korunur.
- **Gönderici silme** (`forget_sender`): bir adrese ait her kayıt (mail, taslak/giden mail, görüşme, talep, atama, hız sınırı olayları)
  tek işlemde silinir. Adresin kendisi kayda yazılmaz; yalnız tuzlu özeti "silme kaydı" olarak tutulur, böylece yedekten geri
  yüklemede (`apply_tombstones`) silinen veri geri gelmez.

Silme yedek dosyalarını kapsamaz: yedeklerin ömrü saklama süresinden uzun olmamalıdır (belgede açıklanır).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .db import epoch, transaction
from .memory import validate_days as validate_memory_days

DEFAULT_DAYS = 30
MIN_DAYS, MAX_DAYS = 1, 3650
EVENT_DAYS = 3  # hız sınırı olayları en uzun pencereden (1 gün) sonra gereksizdir
_SALT = "posta-asistan/silme/v1"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS privacy_tombstone (digest TEXT PRIMARY KEY, at INTEGER NOT NULL);
"""


def address_digest(address: str) -> str:
    return hashlib.sha256((_SALT + address.strip().lower()).encode("utf-8")).hexdigest()


def validate_days(days: int) -> int:
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"saklama süresi {MIN_DAYS}-{MAX_DAYS} gün olmalı")
    return days


@dataclass
class Counts:
    mails: int = 0
    outbox: int = 0
    conversations: int = 0
    requests: int = 0
    events: int = 0
    other: int = 0
    memory: int = 0
    details: dict[str, int] = field(default_factory=dict)

    def total(self) -> int:
        return self.mails + self.outbox + self.conversations + self.requests + self.events + self.other + self.memory

    def as_dict(self) -> dict[str, int]:
        return {"mails": self.mails, "outbox": self.outbox, "conversations": self.conversations, "requests": self.requests,
                "events": self.events, "other": self.other, "memory": self.memory}


class Retention:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    # --- süre dolumu ---------------------------------------------------------

    def purge_expired(self, now: datetime, days: int = DEFAULT_DAYS, memory_days: int | None = None) -> Counts:
        validate_days(days)
        cutoff = epoch(now - timedelta(days=days))
        n = Counts()
        with transaction(self.conn) as c:
            n.mails = c.execute(
                "UPDATE mails SET email_json=NULL WHERE email_json IS NOT NULL AND status IN ('done','failed') AND updated_at<?",
                (cutoff,)).rowcount
            # bitmiş giden mailin içeriği silinir, satır (durum/sayı) kalır; bekleyen taslak ve planlı cevaplara dokunulmaz
            n.outbox = c.execute(
                "UPDATE outbox SET to_addr='', subject='', body='', headers='{}' "
                "WHERE status IN ('sent','cancelled','failed') AND updated_at<? AND (to_addr!='' OR body!='')", (cutoff,)).rowcount
            closed = [r[0] for r in c.execute("SELECT key FROM requests WHERE status='kapandi' AND updated_at<?", (cutoff,))]
            n.requests = self._delete_keys(c, "requests", closed)
            stale = [r[0] for r in c.execute(
                "SELECT key FROM conversations WHERE updated_at<? AND key NOT IN (SELECT key FROM requests)", (cutoff,))]
            n.conversations = self._delete_keys(c, "conversations", stale)
            n.other = self._drop_claims(c, closed + stale)
            n.events = c.execute("DELETE FROM events WHERE at<?", (epoch(now - timedelta(days=EVENT_DAYS)),)).rowcount
            if memory_days is not None and self._has_table(c, "customer_memory"):  # müşteri hafızası kendi (daha uzun) süresiyle
                n.memory += c.execute("DELETE FROM customer_memory WHERE last_at<?", (epoch(now - timedelta(days=validate_memory_days(memory_days))),)).rowcount
        return n

    @staticmethod
    def _has_table(c, name: str) -> bool:
        return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None

    @staticmethod
    def _delete_keys(c, table: str, keys: list[str]) -> int:
        total = 0
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            total += c.execute(f"DELETE FROM {table} WHERE key IN ({','.join('?' * len(chunk))})", chunk).rowcount
        return total

    @staticmethod
    def _drop_claims(c, keys: list[str]) -> int:
        total = 0
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            marks = ",".join("?" * len(chunk))
            if "conv_claim" in tables:
                total += c.execute(f"DELETE FROM conv_claim WHERE conv_key IN ({marks})", chunk).rowcount
        return total

    # --- gönderici silme -------------------------------------------------------

    def forget_sender(self, address: str, now: datetime) -> Counts:
        """Bir adrese ait her kaydı siler ve tuzlu özetini silme kaydı olarak tutar. Adres boşsa/geçersizse ValueError."""
        address = address.strip().lower()
        if "@" not in address or len(address) > 254 or any(ch.isspace() for ch in address):
            raise ValueError("geçerli bir e-posta adresi girin")
        with transaction(self.conn) as c:
            n = self._forget(c, lambda value: value.strip().lower() == address)
            c.execute("INSERT OR IGNORE INTO privacy_tombstone(digest, at) VALUES (?,?)", (address_digest(address), epoch(now)))
        return n

    def apply_tombstones(self) -> Counts:
        """Yedekten geri yükleme sonrası: silme kaydındaki her adresin verisini yeniden siler."""
        digests = {r[0] for r in self.conn.execute("SELECT digest FROM privacy_tombstone")}
        if not digests:
            return Counts()
        with transaction(self.conn) as c:
            return self._forget(c, lambda value: value != "" and address_digest(value) in digests)

    def export_tombstones(self) -> list[str]:
        return [r[0] for r in self.conn.execute("SELECT digest FROM privacy_tombstone ORDER BY at")]

    def import_tombstones(self, digests: list[str], now: datetime) -> int:
        clean = [d for d in digests if len(d) == 64 and all(ch in "0123456789abcdef" for ch in d)]
        with transaction(self.conn) as c:
            for d in clean:
                c.execute("INSERT OR IGNORE INTO privacy_tombstone(digest, at) VALUES (?,?)", (d, epoch(now)))
        return len(clean)

    def _forget(self, c, matches) -> Counts:
        n = Counts()
        # mailler: gönderen eşleşenin içeriği silinir (kayıt/sayı kalır)
        for row in c.execute("SELECT id, email_json FROM mails WHERE email_json IS NOT NULL").fetchall():
            if matches(str(json.loads(row["email_json"]).get("sender", ""))):
                c.execute("UPDATE mails SET email_json=NULL, outcome='', last_error='' WHERE id=?", (row["id"],))
                n.mails += 1
        # giden kutusu: alıcısı eşleşen satırlar tamamen silinir (planlı otomatik cevap da iptal olur)
        conv_keys: set[str] = set()
        for row in c.execute("SELECT id, to_addr, conv_key FROM outbox WHERE to_addr!=''").fetchall():
            if matches(row["to_addr"]):
                c.execute("DELETE FROM outbox WHERE id=?", (row["id"],))
                n.outbox += 1
                if row["conv_key"]:
                    conv_keys.add(row["conv_key"])
        for row in c.execute("SELECT key, data FROM conversations").fetchall():
            if matches(str(json.loads(row["data"]).get("contact", {}).get("email", ""))):
                conv_keys.add(row["key"])
        for row in c.execute("SELECT key, data FROM requests").fetchall():
            if matches(str(json.loads(row["data"]).get("contact", {}).get("email", ""))):
                conv_keys.add(row["key"])
        keys = sorted(conv_keys)
        n.conversations = self._delete_keys(c, "conversations", keys)
        n.requests = self._delete_keys(c, "requests", keys)
        for i in range(0, len(keys), 500):  # bu görüşmelere bağlı kalan giden mailler ve bildirim işaretleri
            chunk = keys[i:i + 500]
            marks = ",".join("?" * len(chunk))
            n.outbox += c.execute(f"DELETE FROM outbox WHERE conv_key IN ({marks})", chunk).rowcount
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "notif_sent" in tables:
                for k in chunk:
                    c.execute("DELETE FROM notif_sent WHERE key LIKE ?", (f"%:{k}%",))
        n.other = self._drop_claims(c, keys)
        if self._has_table(c, "customer_memory"):  # müşteri hafızası da silinir
            for row in c.execute("SELECT address FROM customer_memory").fetchall():
                if matches(row[0]):
                    c.execute("DELETE FROM customer_memory WHERE address=?", (row[0],))
                    n.memory += 1
        for row in c.execute("SELECT id, sender FROM events").fetchall():
            if matches(row["sender"]):
                c.execute("DELETE FROM events WHERE id=?", (row["id"],))
                n.events += 1
        return n
