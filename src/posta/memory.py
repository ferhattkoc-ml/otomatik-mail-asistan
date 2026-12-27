"""Müşteri hafızası (Aşama 3): aynı adres ikinci kez yazınca "bu müşteri daha önce" bilgisini yöneticiye gösterir.

Hafıza ham mail ya da cevap metni DEĞİLDİR; gönderici başına kısa bir kayıttır: ilk/son yazış tarihi, mail sayısı, konu sayıları
(stok, fiyat, teklif...), sözü geçen ürün kodları ve açılan talep numaraları. Kural tabanlıdır, model çağrısı yoktur. Müşteriye giden
cevaba KARIŞMAZ: yalnız panelde yöneticiye gösterilir, yanlış hatırlama riski böylece doğmaz.

Saklama: son yazıştan itibaren varsayılan 180 gün (`memory_days` ayarı). Mail içeriğinin genel süresini uzatmaz. Gönderici silme
(`Retention.forget_sender`) bu kaydı da siler.
"""

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .db import epoch

DEFAULT_MEMORY_DAYS = 180
MIN_DAYS, MAX_DAYS = 1, 3650
MAX_PRODUCTS = 20
MAX_REQUESTS = 20
MAX_LIST = 200
_ADDRESS = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}$")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS customer_memory (
    address    TEXT PRIMARY KEY,
    first_at   INTEGER NOT NULL,
    last_at    INTEGER NOT NULL,
    mails      INTEGER NOT NULL DEFAULT 0,
    topics     TEXT NOT NULL DEFAULT '{}',
    products   TEXT NOT NULL DEFAULT '{}',
    requests   TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS customer_memory_last ON customer_memory(last_at);
"""


def validate_days(days: int) -> int:
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"hafıza süresi {MIN_DAYS}-{MAX_DAYS} gün olmalı")
    return days


@dataclass(frozen=True)
class Memory:
    address: str
    first_at: int
    last_at: int
    mails: int
    topics: dict[str, int] = field(default_factory=dict)
    products: dict[str, int] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)


def _row(r: sqlite3.Row) -> Memory:
    return Memory(r["address"], r["first_at"], r["last_at"], r["mails"], json.loads(r["topics"]), json.loads(r["products"]),
                  json.loads(r["requests"]))


class CustomerMemory:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    def record(self, address: str, now: datetime, *, intent: str = "", codes: list[str] | None = None,
               request_key: str = "") -> bool:
        """Bir müşteri mailini kaydeder. Adres geçersizse hiçbir şey yazmaz (False)."""
        address = address.strip().lower()
        if not _ADDRESS.match(address):
            return False
        t = epoch(now)
        row = self.conn.execute("SELECT * FROM customer_memory WHERE address=?", (address,)).fetchone()
        topics = json.loads(row["topics"]) if row else {}
        products = json.loads(row["products"]) if row else {}
        requests = json.loads(row["requests"]) if row else []
        if intent:
            topics[intent] = topics.get(intent, 0) + 1
        for code in dict.fromkeys(codes or []):  # aynı maildeki tekrarlar bir sayılır
            products[code] = products.get(code, 0) + 1
        if len(products) > MAX_PRODUCTS:  # en seyrek geçenler atılır
            keep = sorted(products.items(), key=lambda kv: -kv[1])[:MAX_PRODUCTS]
            products = dict(keep)
        if request_key and request_key not in requests:
            requests.append(request_key)
            requests = requests[-MAX_REQUESTS:]
        if row:
            self.conn.execute("UPDATE customer_memory SET last_at=?, mails=mails+1, topics=?, products=?, requests=? WHERE address=?",
                              (t, json.dumps(topics), json.dumps(products, ensure_ascii=False), json.dumps(requests), address))
        else:
            self.conn.execute("INSERT INTO customer_memory(address, first_at, last_at, mails, topics, products, requests) VALUES (?,?,?,?,?,?,?)",
                              (address, t, t, 1, json.dumps(topics), json.dumps(products, ensure_ascii=False), json.dumps(requests)))
        return True

    def get(self, address: str) -> Memory | None:
        row = self.conn.execute("SELECT * FROM customer_memory WHERE address=?", (address.strip().lower(),)).fetchone()
        return _row(row) if row else None

    def list(self, query: str = "", limit: int = MAX_LIST) -> list[Memory]:
        limit = max(1, min(limit, MAX_LIST))
        q = query.strip().lower()
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            rows = self.conn.execute("SELECT * FROM customer_memory WHERE address LIKE ? ESCAPE '\\' ORDER BY last_at DESC LIMIT ?",
                                     (like, limit)).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM customer_memory ORDER BY last_at DESC LIMIT ?", (limit,)).fetchall()
        return [_row(r) for r in rows]

    def purge(self, now: datetime, days: int = DEFAULT_MEMORY_DAYS) -> int:
        """Son yazışı `days` günden eski kayıtları siler. Silinen kayıt sayısını döndürür."""
        validate_days(days)
        return self.conn.execute("DELETE FROM customer_memory WHERE last_at < ?", (epoch(now - timedelta(days=days)),)).rowcount

    def forget(self, matches) -> int:
        """`matches(adres)` doğru olan her kaydı siler (gönderici silme ve silme kaydını yeniden uygulama için)."""
        gone = [r["address"] for r in self.conn.execute("SELECT address FROM customer_memory") if matches(r["address"])]
        for address in gone:
            self.conn.execute("DELETE FROM customer_memory WHERE address=?", (address,))
        return len(gone)
