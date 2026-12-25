"""Kalıcı mail kuyruğu.

Gelen mail önce kuyruğa yazılır, sonra işlenir. Sağlayıcı çökse, süreç ölse veya yeniden
başlasa mail kaybolmaz.

- Tekrar işlem koruması: aynı `Message-ID` ikinci kez kuyruğa girmez (`duplicate=True`).
  Message-ID yoksa gönderen+konu+metin özetinden anahtar türetilir.
- `claim` en eski hazır maili KİLİTLER (kira). Kira süresi dolmuş "işleniyor" mailler
  (süreç çökmüş) yeniden alınır; ama her alışta deneme sayısı artar, böylece çöken bir mail
  sonsuza kadar dönmez: `max_attempts` aşılınca `failed` olur ve panelde görünür.
- `fail` mail içeriğini değil yalnız kısa hata notunu saklar. Yeniden deneme zamanı
  (`retry_at`) verilir; verilmezse hemen hazırdır.
- `QueuedMail.waited` bekleme süresini verir. Çok beklemiş mailin otomatik gönderilmeyip
  taslağa düşmesi kararı 6.2'dedir; burada yalnız süre bilgisi sağlanır.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from .db import epoch, transaction
from .models import Email

MAX_ERROR_CHARS = 200


class MailStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    DONE = "done"
    FAILED = "failed"  # deneme hakkı bitti: insan bakmalı


@dataclass(frozen=True)
class QueuedMail:
    id: int
    email: Email
    attempts: int
    received_at: int

    def waited(self, now: datetime) -> int:
        """Kuyrukta geçen süre (saniye)."""
        return max(0, epoch(now) - self.received_at)


@dataclass(frozen=True)
class Enqueued:
    id: int
    duplicate: bool


def dedupe_key(email: Email) -> str:
    mid = (email.message_id or "").strip().lower()
    if mid:
        return "id:" + mid
    digest = hashlib.sha256("\x1f".join([email.sender.lower(), email.subject, email.text]).encode()).hexdigest()
    return "h:" + digest


class MailQueue:
    def __init__(self, conn: sqlite3.Connection, *, max_attempts: int = 3, lease_seconds: int = 300) -> None:
        if max_attempts < 1 or lease_seconds < 1:
            raise ValueError("max_attempts ve lease_seconds en az 1 olmalı")
        self.conn, self.max_attempts, self.lease = conn, max_attempts, lease_seconds

    def enqueue(self, email: Email, now: datetime) -> Enqueued:
        key, t = dedupe_key(email), epoch(now)
        with transaction(self.conn) as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO mails(dedupe_key, received_at, status, updated_at, email_json) "
                "VALUES (?,?,?,?,?)",
                (key, t, MailStatus.QUEUED.value, t, email.model_dump_json()),
            )
            if cur.rowcount:
                return Enqueued(cur.lastrowid, False)
            row = c.execute("SELECT id FROM mails WHERE dedupe_key=?", (key,)).fetchone()
            return Enqueued(row["id"], True)

    def claim(self, now: datetime) -> QueuedMail | None:
        """En eski hazır maili kilitleyip döndürür; yoksa None."""
        t = epoch(now)
        with transaction(self.conn) as c:
            # Süreç çökmüş: kirası dolan "işleniyor" mailler hazır sayılır (deneme hakkı yoksa failed).
            c.execute(
                "UPDATE mails SET status=?, last_error='işlem yarıda kaldı', updated_at=? "
                "WHERE status=? AND lease_until<=? AND attempts>=?",
                (MailStatus.FAILED.value, t, MailStatus.PROCESSING.value, t, self.max_attempts),
            )
            row = c.execute(
                "SELECT id, attempts, received_at, email_json FROM mails "
                "WHERE ((status=? AND not_before<=?) OR (status=? AND lease_until<=?)) "
                "AND email_json IS NOT NULL ORDER BY id LIMIT 1",
                (MailStatus.QUEUED.value, t, MailStatus.PROCESSING.value, t),
            ).fetchone()
            if row is None:
                return None
            c.execute(
                "UPDATE mails SET status=?, attempts=attempts+1, lease_until=?, updated_at=? WHERE id=?",
                (MailStatus.PROCESSING.value, t + self.lease, t, row["id"]),
            )
            return QueuedMail(row["id"], Email.model_validate(json.loads(row["email_json"])),
                              row["attempts"] + 1, row["received_at"])

    def complete(self, mail_id: int, now: datetime, outcome: str = "") -> None:
        self._finish(mail_id, now, MailStatus.DONE, outcome=outcome[:MAX_ERROR_CHARS])

    def fail(self, mail_id: int, now: datetime, error: str, retry_at: datetime | None = None) -> MailStatus:
        """Hata kaydı. Deneme hakkı kaldıysa mail yeniden kuyruğa girer, yoksa `failed` olur."""
        with transaction(self.conn) as c:
            row = c.execute("SELECT attempts FROM mails WHERE id=?", (mail_id,)).fetchone()
            if row is None:
                raise KeyError(mail_id)
            t = epoch(now)
            if row["attempts"] >= self.max_attempts:
                status, not_before = MailStatus.FAILED, 0
            else:
                status, not_before = MailStatus.QUEUED, epoch(retry_at) if retry_at else t
            c.execute(
                "UPDATE mails SET status=?, not_before=?, lease_until=0, last_error=?, updated_at=? WHERE id=?",
                (status.value, not_before, error[:MAX_ERROR_CHARS], t, mail_id),
            )
            return status

    def _finish(self, mail_id: int, now: datetime, status: MailStatus, outcome: str = "") -> None:
        with transaction(self.conn) as c:
            cur = c.execute(
                "UPDATE mails SET status=?, outcome=?, lease_until=0, updated_at=? WHERE id=?",
                (status.value, outcome, epoch(now), mail_id),
            )
            if not cur.rowcount:
                raise KeyError(mail_id)

    def incoming(self, message_id: str) -> Email | None:
        """Bir cevabın yanıtladığı gelen mail (panelde "müşteri ne yazdı" için). İçerik saklama süresiyle silinmişse None."""
        bare = (message_id or "").strip().lower()
        keys = {"id:" + bare, "id:" + bare.strip("<>"), "id:<" + bare.strip("<>") + ">"}
        row = self.conn.execute(
            f"SELECT email_json FROM mails WHERE dedupe_key IN ({','.join('?' * len(keys))}) AND email_json IS NOT NULL", tuple(keys)).fetchone()
        return Email.model_validate(json.loads(row["email_json"])) if row else None

    def counts(self) -> dict[str, int]:
        out = {s.value: 0 for s in MailStatus}
        for row in self.conn.execute("SELECT status, COUNT(*) n FROM mails GROUP BY status"):
            out[row["status"]] = row["n"]
        return out

    def purge_content(self, older_than: datetime) -> int:
        """Bitmiş (done/failed) maillerin içeriğini siler; kayıt ve sayılar kalır. Saklama süresi (13.1) kullanır."""
        with transaction(self.conn) as c:
            cur = c.execute(
                "UPDATE mails SET email_json=NULL WHERE email_json IS NOT NULL AND status IN (?,?) AND updated_at<?",
                (MailStatus.DONE.value, MailStatus.FAILED.value, epoch(older_than)),
            )
            return cur.rowcount
