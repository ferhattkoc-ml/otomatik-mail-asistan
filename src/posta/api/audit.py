"""Denetim kaydı: panelden yapılan her veri değiştirme kimin, ne zaman, neyi, eski ve yeni değerle yaptığını tutar.

İş verisi ve kimlik tablolarından ayrı tek tablo; yalnız eklenir, güncellenmez ve silinmez (saklama süresi
13.1'de ele alınır). Müşteri içeriği (mail metni, iletişim bilgisi) kayda yazılmaz, yalnız kimlik ve durum yazılır.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime

from ..db import epoch

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_log (
    id     INTEGER PRIMARY KEY,
    at     INTEGER NOT NULL,
    actor  TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    old    TEXT NOT NULL DEFAULT '',
    new    TEXT NOT NULL DEFAULT ''
);
"""


class AuditLog:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    def add(self, now: datetime, actor: str, action: str, target: str, old: str = "", new: str = "") -> None:
        self.conn.execute("INSERT INTO audit_log(at, actor, action, target, old, new) VALUES (?,?,?,?,?,?)",
                          (epoch(now), actor, action, target[:200], old[:100], new[:100]))

    def recent(self, limit: int = 50) -> list[dict[str, object]]:
        rows = self.conn.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),))
        return [dict(r) for r in rows]
