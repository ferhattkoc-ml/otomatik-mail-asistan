"""Asistanın (çalıştırıcı sürecin) sağlık kaydı (11.2).

Çalıştırıcı her turda `beat` ile bir satır günceller; API bunu okur. API ile çalıştırıcı ayrı süreçler olabilir, ortak nokta veritabanıdır.
Durum: `baslamadi` (hiç çalışmadı), `calisiyor`, `ayar_eksik` (model anahtarı veya mail kutusu girilmemiş), `hata`, `durdu`
(son nabız `STALE_AFTER` saniyeden eski). Kayıtta müşteri verisi, parola veya hata ayrıntısı yoktur.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from .db import epoch

STALE_AFTER = 5 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS worker_status (
    id INTEGER PRIMARY KEY CHECK (id=1),
    started_at INTEGER NOT NULL, heartbeat_at INTEGER NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    last_run_at INTEGER NOT NULL DEFAULT 0, last_mail_at INTEGER NOT NULL DEFAULT 0,
    fetch_error TEXT NOT NULL DEFAULT '', runs INTEGER NOT NULL DEFAULT 0, processed INTEGER NOT NULL DEFAULT 0
);
"""


@dataclass(frozen=True)
class Health:
    state: str            # baslamadi | calisiyor | ayar_eksik | hata | durdu
    note: str
    started_at: int
    heartbeat_at: int
    last_run_at: int
    last_mail_at: int
    fetch_error: str
    runs: int
    processed: int

    @property
    def ok(self) -> bool:
        return self.state in {"calisiyor", "baslamadi"}


class WorkerStatus:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    def start(self, now: datetime) -> None:
        t = epoch(now)
        self.conn.execute(
            "INSERT INTO worker_status(id, started_at, heartbeat_at, state) VALUES (1,?,?,'calisiyor') "
            "ON CONFLICT(id) DO UPDATE SET started_at=excluded.started_at, heartbeat_at=excluded.heartbeat_at, state='calisiyor', note=''",
            (t, t))

    def beat(self, now: datetime, state: str, note: str = "", *, ran: bool = False, mail: bool = False,
             processed: int = 0, fetch_error: str = "") -> None:
        t = epoch(now)
        self.start(now) if self.conn.execute("SELECT 1 FROM worker_status").fetchone() is None else None
        self.conn.execute(
            "UPDATE worker_status SET heartbeat_at=?, state=?, note=?, fetch_error=?, "
            "last_run_at=CASE WHEN ? THEN ? ELSE last_run_at END, last_mail_at=CASE WHEN ? THEN ? ELSE last_mail_at END, "
            "runs=runs+?, processed=processed+? WHERE id=1",
            (t, state, note[:200], fetch_error[:200], int(ran), t, int(mail), t, int(ran), processed))

    def read(self, now: datetime) -> Health:
        row = self.conn.execute("SELECT * FROM worker_status WHERE id=1").fetchone()
        if row is None:
            return Health("baslamadi", "", 0, 0, 0, 0, "", 0, 0)
        state = "durdu" if epoch(now) - row["heartbeat_at"] > STALE_AFTER else row["state"]
        return Health(state, row["note"], row["started_at"], row["heartbeat_at"], row["last_run_at"], row["last_mail_at"],
                      row["fetch_error"], row["runs"], row["processed"])
