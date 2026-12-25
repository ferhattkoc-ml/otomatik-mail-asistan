"""Atama ve kilit (10.1): bir görüşme aynı anda tek kişiye atanır, başkası yazmaya çalışırsa uyarı alır.

- **Atama:** kalıcı sorumlu (kullanıcı adı). Boş bırakılabilir.
- **Kilit:** kısa ömürlü (varsayılan 2 dk), sayfa açıkken yenilenen düzenleme kilidi. Sahibi (kullanıcı, istemci) çiftidir:
  aynı kullanıcı iki sekmede de çakışır, çünkü sekme başına rastgele bir istemci kimliği kullanılır.
  Kilit yoksa veya süresi dolmuşsa herkes yazabilir; başkasının geçerli kilidi varsa veri değiştiren işlemler reddedilir.
- Kimlik katmanından bağımsızdır: kullanıcılar yalnız ad olarak tutulur, çok kullanıcılı yapıya geçişte değişmez.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from ..db import epoch, transaction

LOCK_SECONDS = 120

_SCHEMA = """
CREATE TABLE IF NOT EXISTS conv_claim (
    conv_key TEXT PRIMARY KEY, assignee TEXT NOT NULL DEFAULT '',
    lock_user TEXT NOT NULL DEFAULT '', lock_client TEXT NOT NULL DEFAULT '', lock_until INTEGER NOT NULL DEFAULT 0
);
"""


class Locked(Exception):
    def __init__(self, holder: str, until: int) -> None:
        super().__init__(f"{holder} düzenliyor")
        self.holder, self.until = holder, until


@dataclass(frozen=True)
class ClaimView:
    assignee: str
    lock_holder: str
    lock_until: int
    lock_mine: bool


class Claims:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    def view(self, key: str, user: str, client: str, now: datetime) -> ClaimView:
        row = self.conn.execute("SELECT * FROM conv_claim WHERE conv_key=?", (key,)).fetchone()
        if row is None:
            return ClaimView("", "", 0, False)
        live = row["lock_until"] > epoch(now) and row["lock_user"] != ""
        mine = live and row["lock_user"] == user and row["lock_client"] == client
        return ClaimView(row["assignee"], row["lock_user"] if live else "", row["lock_until"] if live else 0, mine)

    def assignees(self) -> dict[str, str]:
        return {r["conv_key"]: r["assignee"] for r in self.conn.execute(
            "SELECT conv_key, assignee FROM conv_claim WHERE assignee != ''")}

    def acquire(self, key: str, user: str, client: str, now: datetime) -> ClaimView:
        """Kilidi alır veya yeniler; başkasının geçerli kilidi varsa `Locked`."""
        t = epoch(now)
        with transaction(self.conn) as c:
            row = c.execute("SELECT * FROM conv_claim WHERE conv_key=?", (key,)).fetchone()
            if row and row["lock_until"] > t and row["lock_user"] and (row["lock_user"], row["lock_client"]) != (user, client):
                raise Locked(row["lock_user"], row["lock_until"])
            c.execute("INSERT INTO conv_claim(conv_key, lock_user, lock_client, lock_until) VALUES (?,?,?,?) "
                      "ON CONFLICT(conv_key) DO UPDATE SET lock_user=excluded.lock_user, lock_client=excluded.lock_client, "
                      "lock_until=excluded.lock_until", (key, user, client, t + LOCK_SECONDS))
        return self.view(key, user, client, now)

    def release(self, key: str, user: str, client: str) -> None:
        self.conn.execute("UPDATE conv_claim SET lock_user='', lock_client='', lock_until=0 "
                          "WHERE conv_key=? AND lock_user=? AND lock_client=?", (key, user, client))

    def require_free_or_mine(self, key: str, user: str, client: str, now: datetime) -> None:
        v = self.view(key, user, client, now)
        if v.lock_holder and not v.lock_mine:
            raise Locked(v.lock_holder, v.lock_until)

    def assign(self, key: str, assignee: str) -> None:
        self.conn.execute("INSERT INTO conv_claim(conv_key, assignee) VALUES (?,?) "
                          "ON CONFLICT(conv_key) DO UPDATE SET assignee=excluded.assignee", (key, assignee))
