"""Bildirimler (10.2): panel içi dikkat listesi ve isteğe bağlı webhook (Slack, Teams, genel).

- **Dikkat listesi** (`Notifier.current`): şu an insan bekleyen işler: yeni talep, onay bekleyen taslak, devirdeki görüşme,
  başarısız gönderim ve belirlenen süreden uzun bekleyen talep için hatırlatma. Panel bunu sayaç ve liste olarak gösterir.
- **Webhook** (`Notifier.dispatch`): yalnız henüz bildirilmemiş maddeler için tek bir özet mesajı gönderir. Mesaj yalnız
  sayı içerir (ad, adres, mail metni, talep numarası yok), ayrıntı panelde. Alan adı gönderen kimliği taşımaz.
- Her madde kararlı bir anahtarla bir kez bildirilir; hatırlatma gün başına bir kez. Webhook ilk kurulduğunda mevcut
  maddeler "bildirilmiş" sayılır, yoksa geçmiş birikim tek seferde dökülür.
- Gönderen süreç (komut `posta bildir`, ileride işçi) `dispatch`i düzenli çağırır; API yalnız okur.
"""

from __future__ import annotations

import ipaddress
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from urllib.parse import urlparse

from .db import epoch
from .health import WorkerStatus
from .outbox import OutboxKind, OutboxStatus
from .providers import Transport, _urllib_transport

STALE_HOURS = 4
MAX_ITEMS = 200

KIND_LABEL = {
    "request": "Yeni talep",
    "draft": "Onay bekleyen taslak",
    "handoff": "Devirdeki görüşme",
    "failed": "Başarısız gönderim",
    "stale": "Uzun süredir bekleyen talep",
    "worker": "Asistan çalışmıyor",
    "mailbox": "Mail kutusuna ulaşılamıyor",
    "catalog": "Katalog eşitlemesi dikkat istiyor",
}
_WEBHOOK_SUMMARY = {
    "request": "yeni talep", "draft": "onay bekleyen taslak", "handoff": "devirdeki görüşme",
    "failed": "başarısız gönderim", "stale": "uzun süredir bekleyen talep",
    "worker": "asistan çalışmıyor", "mailbox": "mail kutusu hatası", "catalog": "katalog eşitleme sorunu",
}

_SCHEMA = "CREATE TABLE IF NOT EXISTS notif_sent (key TEXT PRIMARY KEY, at INTEGER NOT NULL);"


@dataclass(frozen=True)
class Item:
    key: str
    kind: str
    ref: str       # panelde açılacak kayıt (talep/görüşme anahtarı veya gönderi numarası)
    since: int

    @property
    def label(self) -> str:
        return KIND_LABEL[self.kind]


def validate_webhook_url(url: str) -> str:
    """Yalnız https; kimlik bilgisi, localhost ve özel ağ adresleri reddedilir (sunucudan iç ağa istek atılmasın)."""
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or len(url) > 512:
        raise ValueError("webhook adresi https:// ile başlamalı, kullanıcı/parola içermemeli")
    host = parsed.hostname.lower()
    if host == "localhost" or host.endswith((".local", ".internal", ".localhost")):
        raise ValueError("yerel adreslere webhook gönderilemez")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_unspecified:
        raise ValueError("özel ağ adreslerine webhook gönderilemez")
    return url


class Notifier:
    def __init__(self, conn: sqlite3.Connection, stale_hours: int = STALE_HOURS) -> None:
        self.conn = conn
        self.stale_seconds = stale_hours * 3600
        conn.executescript(_SCHEMA)
        self.worker = WorkerStatus(conn)

    # --- dikkat listesi -------------------------------------------------------

    def current(self, now: datetime) -> list[Item]:
        t = epoch(now)
        items: list[Item] = []
        for r in self.conn.execute("SELECT key, updated_at FROM requests WHERE status='yeni' ORDER BY updated_at DESC LIMIT ?",
                                   (MAX_ITEMS,)):
            # talep tarihi yalnız gün; bekleme süresi son hareketten (kayıt/güncelleme zamanı) sayılır
            items.append(Item(f"request:{r['key']}", "request", r["key"], r["updated_at"]))
            if t - r["updated_at"] >= self.stale_seconds:
                items.append(Item(f"stale:{r['key']}:{t // 86400}", "stale", r["key"], r["updated_at"]))
        for r in self.conn.execute("SELECT id, conv_key, send_at FROM outbox WHERE kind=? AND status=? LIMIT ?",
                                   (OutboxKind.DRAFT.value, OutboxStatus.PENDING.value, MAX_ITEMS)):
            items.append(Item(f"draft:{r['id']}", "draft", r["conv_key"] or str(r["id"]), r["send_at"]))
        for r in self.conn.execute("SELECT id, conv_key, send_at FROM outbox WHERE status=? LIMIT ?",
                                   (OutboxStatus.FAILED.value, MAX_ITEMS)):
            items.append(Item(f"failed:{r['id']}", "failed", r["conv_key"] or str(r["id"]), r["send_at"]))
        for r in self.conn.execute("SELECT key, data, updated_at FROM conversations ORDER BY updated_at DESC LIMIT 1000"):
            if json.loads(r["data"]).get("owner") == "devirde":
                items.append(Item(f"handoff:{r['key']}", "handoff", r["key"], r["updated_at"]))
        row = self.conn.execute("SELECT value FROM app_setting WHERE key='catalog_sync_state'").fetchone() \
            if self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='app_setting'").fetchone() else None
        if row:
            state = json.loads(row["value"])
            if state.get("status") in ("hata", "bekliyor"):  # aynı sonuç bir kez bildirilir (anahtar zamanı içerir)
                items.append(Item(f"catalog:{state['at']}", "catalog", state.get("note", ""), state["at"]))
        health = self.worker.read(now)
        if health.state == "durdu":  # bir kesinti bir kez bildirilir (anahtar son nabzı içerir)
            items.append(Item(f"worker:{health.heartbeat_at}", "worker", "asistan", health.heartbeat_at))
        elif health.state in {"hata", "ayar_eksik"} and health.heartbeat_at:
            items.append(Item(f"worker:{health.state}:{t // 86400}", "worker", health.note or health.state, health.heartbeat_at))
        if health.fetch_error and health.state == "calisiyor":
            items.append(Item(f"mailbox:{t // 86400}", "mailbox", health.fetch_error, health.heartbeat_at))
        items.sort(key=lambda i: i.since, reverse=True)
        return items[:MAX_ITEMS]

    # --- webhook --------------------------------------------------------------

    def _unsent(self, now: datetime) -> list[Item]:
        sent = {r[0] for r in self.conn.execute("SELECT key FROM notif_sent")}
        return [i for i in self.current(now) if i.key not in sent]

    def baseline(self, now: datetime) -> None:
        """Webhook ilk kurulurken mevcut maddeleri bildirilmiş say."""
        self._mark(self._unsent(now), now)

    def _mark(self, items: list[Item], now: datetime) -> None:
        self.conn.executemany("INSERT OR IGNORE INTO notif_sent(key, at) VALUES (?,?)", [(i.key, epoch(now)) for i in items])
        self.conn.execute("DELETE FROM notif_sent WHERE at<?", (epoch(now) - 30 * 86400,))

    @staticmethod
    def summary(items: list[Item]) -> str:
        counts: dict[str, int] = {}
        for i in items:
            counts[i.kind] = counts.get(i.kind, 0) + 1
        parts = [f"{n} {_WEBHOOK_SUMMARY[k]}" for k, n in counts.items()]
        return "Posta Asistan: " + ", ".join(parts) + ". Ayrıntı panelde."

    @staticmethod
    def post(url: str, text: str, transport: Transport | None = None) -> tuple[bool, str]:
        body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
        try:
            status, _ = (transport or _urllib_transport)(url, {"content-type": "application/json"}, body, 10.0)
        except Exception as exc:  # ağ hatası: ayrıntı (adres) yazılmaz
            return False, f"gönderilemedi ({type(exc).__name__})"
        return (200 <= status < 300), (f"HTTP {status}" if not 200 <= status < 300 else "tamam")

    def dispatch(self, url: str, now: datetime, transport: Transport | None = None) -> tuple[int, str]:
        """Bildirilmemiş maddeleri tek mesajla yollar. (madde sayısı, sonuç). Hata olursa maddeler işaretlenmez, sonra yeniden denenir."""
        items = self._unsent(now)
        if not items:
            return 0, "bildirilecek yeni madde yok"
        ok, note = self.post(url, self.summary(items), transport)
        if ok:
            self._mark(items, now)
            return len(items), note
        return 0, note
