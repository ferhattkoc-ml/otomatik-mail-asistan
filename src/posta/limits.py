"""Hız sınırları ve günlük otomatik gönderim tavanı (SQLite'ta kalıcı).

Amaç mail bombası, maliyet saldırısı ve cevap döngüsünü kesmek:
- Gelen mail: gönderen başına ve alan adı başına pencere sınırı. Aşılırsa asistan susar
  (mail yalnız panele düşer), model çağrısı yapılmaz, para harcanmaz.
- Otomatik gönderim: günlük genel tavan. Aşılırsa cevap otomatik gitmez, taslağa düşer.
Kayıt, kararın VERİLDİĞİ anda yapılır (`check_incoming` sayar), böylece paralel işlemler
sınırı birlikte aşamaz. Adresler küçük harfe çevrilir.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime

from .db import epoch, transaction

INCOMING = "incoming"
AUTO_SEND = "auto_send"


def _domain(address: str) -> str:
    return address.rsplit("@", 1)[-1].strip().lower() if "@" in address else ""


@dataclass(frozen=True)
class RateRule:
    count: int
    window_seconds: int

    def __post_init__(self) -> None:
        if self.count < 1 or self.window_seconds < 1:
            raise ValueError("count ve window_seconds en az 1 olmalı")


@dataclass(frozen=True)
class RateLimits:
    per_sender: RateRule = RateRule(10, 3600)    # bir gönderenden saatte en fazla 10 mail
    per_domain: RateRule = RateRule(50, 3600)    # bir alan adından saatte en fazla 50 mail
    daily_auto_sends: int = 500                  # bir günde (24 saat) en fazla otomatik gönderim

    def __post_init__(self) -> None:
        if self.daily_auto_sends < 1:
            raise ValueError("daily_auto_sends en az 1 olmalı")


@dataclass(frozen=True)
class LimitVerdict:
    allowed: bool
    reason: str = ""


class RateLimiter:
    def __init__(self, conn: sqlite3.Connection, limits: RateLimits = RateLimits()) -> None:
        self.conn, self.limits = conn, limits

    def _count(self, c: sqlite3.Connection, kind: str, column: str, value: str, since: int) -> int:
        # `column` yalnız bu dosyadaki sabit iki değerden gelir (sender/domain), kullanıcı girdisi değil.
        return c.execute(
            f"SELECT COUNT(*) FROM events WHERE kind=? AND {column}=? AND at>?", (kind, value, since)
        ).fetchone()[0]

    def check_incoming(self, sender: str, now: datetime) -> LimitVerdict:
        """Gelen maili sayar ve sınır aşıldıysa reddeder. Reddedilen mail de sayılır (bomba kendini besler)."""
        sender, domain, t = sender.strip().lower(), _domain(sender), epoch(now)
        with transaction(self.conn) as c:
            s = self._count(c, INCOMING, "sender", sender, t - self.limits.per_sender.window_seconds)
            d = self._count(c, INCOMING, "domain", domain, t - self.limits.per_domain.window_seconds) if domain else 0
            c.execute("INSERT INTO events(kind, sender, domain, at) VALUES (?,?,?,?)", (INCOMING, sender, domain, t))
        if s >= self.limits.per_sender.count:
            return LimitVerdict(False, "gönderen hız sınırı aşıldı")
        if domain and d >= self.limits.per_domain.count:
            return LimitVerdict(False, "alan adı hız sınırı aşıldı")
        return LimitVerdict(True)

    def auto_sends_today(self, now: datetime) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM events WHERE kind=? AND at>?", (AUTO_SEND, epoch(now) - 86400)
        ).fetchone()[0]

    def try_reserve_auto_send(self, recipient: str, now: datetime) -> LimitVerdict:
        """Günlük tavan doluysa reddeder; değilse bir gönderim hakkını ayırır (aynı anda sayar)."""
        t = epoch(now)
        with transaction(self.conn) as c:
            n = c.execute("SELECT COUNT(*) FROM events WHERE kind=? AND at>?", (AUTO_SEND, t - 86400)).fetchone()[0]
            if n >= self.limits.daily_auto_sends:
                return LimitVerdict(False, "günlük otomatik gönderim tavanı doldu")
            c.execute("INSERT INTO events(kind, sender, domain, at) VALUES (?,?,?,?)",
                      (AUTO_SEND, recipient.strip().lower(), _domain(recipient), t))
        return LimitVerdict(True)

    def purge(self, older_than: datetime) -> int:
        """Eski olay kayıtlarını siler (en uzun pencereden eski olanlar gereksizdir)."""
        with transaction(self.conn) as c:
            return c.execute("DELETE FROM events WHERE at<?", (epoch(older_than),)).rowcount
