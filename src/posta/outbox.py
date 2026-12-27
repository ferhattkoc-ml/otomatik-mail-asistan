"""Giden kutusu: otomatik cevaplar (gecikmeli) ve insan onayı bekleyen taslaklar.

- `auto`: cevap `send_at` anında gider. Bu süre, panelden iptal edilebilsin diye beklenir
  (`cancel`). Süre dolunca `flush` gönderir.
- `draft`: otomatik gitmedi (kapalı, limit, çok beklemiş...). Nedenleri kayıtlıdır. İnsan
  `approve` ederse hemen gönderilecek duruma geçer, `discard` ederse silinir.
- Gönderim hatasında geçici hata (`retryable`) artan beklemeyle yeniden denenir, deneme
  hakkı bitince veya hata kalıcıysa `failed` olur ve panelde görünür; hiçbir şey sessizce
  kaybolmaz. Hata notu yalnız kısa metindir, mail içeriği yazılmaz.
- Aynı kayıt iki kez gönderilmez: göndermeden önce durum `sending`e alınır.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from .db import epoch, transaction
from .mail_io import MailSendError, MailSender, OutgoingMail

MAX_ERROR_CHARS = 200
BACKOFF_SECONDS = (60, 300, 900)
MAX_SEND_ATTEMPTS = 4
EDITED = "metin elle düzenlendi"


class OutboxKind(str, Enum):
    AUTO = "auto"
    DRAFT = "draft"


class OutboxStatus(str, Enum):
    PENDING = "pending"      # auto: zamanı bekliyor; draft: insan bekliyor
    SENDING = "sending"
    SENT = "sent"
    CANCELLED = "cancelled"  # iptal veya taslak silindi
    FAILED = "failed"


@dataclass(frozen=True)
class OutboxEntry:
    id: int
    mail: OutgoingMail
    kind: OutboxKind
    status: OutboxStatus
    send_at: int
    reasons: list[str]
    conv_key: str
    attempts: int
    last_error: str


def _entry(row: sqlite3.Row) -> OutboxEntry:
    return OutboxEntry(
        id=row["id"],
        mail=OutgoingMail(row["to_addr"], row["subject"], row["body"], json.loads(row["headers"]), row["message_id"]),
        kind=OutboxKind(row["kind"]),
        status=OutboxStatus(row["status"]),
        send_at=row["send_at"],
        reasons=json.loads(row["reasons"]),
        conv_key=row["conv_key"],
        attempts=row["attempts"],
        last_error=row["last_error"],
    )


class Outbox:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def _add(self, mail: OutgoingMail, kind: OutboxKind, send_at: int, reasons: list[str],
             conv_key: str, mail_id: int | None, now: datetime) -> int:
        t = epoch(now)
        with transaction(self.conn) as c:
            cur = c.execute(
                "INSERT INTO outbox(mail_id, conv_key, to_addr, subject, body, headers, message_id, kind, status,"
                " send_at, reasons, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (mail_id, conv_key, mail.to, mail.subject, mail.body, json.dumps(mail.headers, ensure_ascii=False),
                 mail.message_id, kind.value, OutboxStatus.PENDING.value, send_at,
                 json.dumps(reasons, ensure_ascii=False), t, t),
            )
            return int(cur.lastrowid)

    def add_auto(self, mail: OutgoingMail, now: datetime, delay_seconds: int = 0, *, conv_key: str = "",
                 mail_id: int | None = None) -> int:
        return self._add(mail, OutboxKind.AUTO, epoch(now) + max(0, delay_seconds), [], conv_key, mail_id, now)

    def add_draft(self, mail: OutgoingMail, now: datetime, reasons: list[str], *, conv_key: str = "",
                  mail_id: int | None = None) -> int:
        return self._add(mail, OutboxKind.DRAFT, 0, reasons, conv_key, mail_id, now)

    def get(self, entry_id: int) -> OutboxEntry | None:
        row = self.conn.execute("SELECT * FROM outbox WHERE id=?", (entry_id,)).fetchone()
        return _entry(row) if row else None

    def drafts(self) -> list[OutboxEntry]:
        rows = self.conn.execute(
            "SELECT * FROM outbox WHERE kind=? AND status=? ORDER BY id", (OutboxKind.DRAFT.value, OutboxStatus.PENDING.value)
        ).fetchall()
        return [_entry(r) for r in rows]

    def list(self, status: OutboxStatus | None = None) -> list[OutboxEntry]:
        if status is None:
            rows = self.conn.execute("SELECT * FROM outbox ORDER BY id").fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM outbox WHERE status=? ORDER BY id", (status.value,)).fetchall()
        return [_entry(r) for r in rows]

    # --- insan eylemleri ---------------------------------------------------

    def cancel(self, entry_id: int, now: datetime) -> bool:
        """Bekleyen otomatik cevabı iptal eder. Zaten gitmişse False."""
        return self._transition(entry_id, now, OutboxStatus.PENDING, OutboxStatus.CANCELLED,
                                kinds=(OutboxKind.AUTO,))

    def discard(self, entry_id: int, now: datetime) -> bool:
        return self._transition(entry_id, now, OutboxStatus.PENDING, OutboxStatus.CANCELLED,
                                kinds=(OutboxKind.DRAFT,))

    def edit_body(self, entry_id: int, body: str, now: datetime) -> bool:
        """Onay bekleyen taslağın metnini değiştirir; nedenler listesine "elle düzenlendi" işareti eklenir. Başka durumda False."""
        with transaction(self.conn) as c:
            row = c.execute("SELECT reasons FROM outbox WHERE id=? AND kind=? AND status=?",
                            (entry_id, OutboxKind.DRAFT.value, OutboxStatus.PENDING.value)).fetchone()
            if row is None:
                return False
            reasons = json.loads(row["reasons"])
            if EDITED not in reasons:
                reasons.append(EDITED)
            c.execute("UPDATE outbox SET body=?, reasons=?, updated_at=? WHERE id=?",
                      (body, json.dumps(reasons, ensure_ascii=False), epoch(now), entry_id))
            return True

    def approve(self, entry_id: int, now: datetime) -> bool:
        """Taslağı onaylar: hemen gönderilecek duruma geçer (`flush` gönderir)."""
        t = epoch(now)
        with transaction(self.conn) as c:
            row = c.execute("SELECT headers FROM outbox WHERE id=? AND kind=? AND status=?",
                            (entry_id, OutboxKind.DRAFT.value, OutboxStatus.PENDING.value)).fetchone()
            if row is None:
                return False
            # İnsan onayıyla giden cevap otomatik cevap değildir: otomatik başlıklar kalkar (RFC 3834).
            headers = {k: v for k, v in json.loads(row["headers"]).items()
                       if k.lower() not in ("auto-submitted", "x-auto-response-suppress")}
            c.execute("UPDATE outbox SET kind=?, send_at=?, headers=?, updated_at=? WHERE id=?",
                      (OutboxKind.AUTO.value, t, json.dumps(headers, ensure_ascii=False), t, entry_id))
            return True

    def _transition(self, entry_id: int, now: datetime, src: OutboxStatus, dst: OutboxStatus,
                    kinds: tuple[OutboxKind, ...]) -> bool:
        marks = ",".join("?" for _ in kinds)
        with transaction(self.conn) as c:
            cur = c.execute(
                f"UPDATE outbox SET status=?, updated_at=? WHERE id=? AND status=? AND kind IN ({marks})",
                (dst.value, epoch(now), entry_id, src.value, *[k.value for k in kinds]),
            )
            return bool(cur.rowcount)

    # --- gönderim ----------------------------------------------------------

    def _claim_due(self, now: datetime) -> list[sqlite3.Row]:
        t = epoch(now)
        with transaction(self.conn) as c:
            rows = c.execute(
                "SELECT * FROM outbox WHERE kind=? AND status=? AND send_at<=? ORDER BY send_at, id",
                (OutboxKind.AUTO.value, OutboxStatus.PENDING.value, t),
            ).fetchall()
            for r in rows:
                c.execute("UPDATE outbox SET status=?, attempts=attempts+1, updated_at=? WHERE id=?",
                          (OutboxStatus.SENDING.value, t, r["id"]))
        return rows

    def flush(self, sender: MailSender, now: datetime) -> dict[str, int]:
        """Zamanı gelen otomatik cevapları gönderir. Sayıları döndürür."""
        result = {"sent": 0, "retry": 0, "failed": 0}
        for row in self._claim_due(now):
            entry = _entry(row)
            attempts = row["attempts"] + 1
            t = epoch(now)
            try:
                sender.send(entry.mail)
            except MailSendError as exc:
                note = str(exc)[:MAX_ERROR_CHARS]
                if exc.retryable and attempts < MAX_SEND_ATTEMPTS:
                    delay = BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS)) - 1]
                    self._set(row["id"], OutboxStatus.PENDING, now, note, send_at=t + delay)
                    result["retry"] += 1
                else:
                    self._set(row["id"], OutboxStatus.FAILED, now, note)
                    result["failed"] += 1
                continue
            except Exception as exc:  # noqa: BLE001 - beklenmeyen gönderici hatası da kayıt altına alınır
                self._set(row["id"], OutboxStatus.FAILED, now, f"beklenmeyen hata: {type(exc).__name__}")
                result["failed"] += 1
                continue
            self._set(row["id"], OutboxStatus.SENT, now, "")
            result["sent"] += 1
        return result

    def _set(self, entry_id: int, status: OutboxStatus, now: datetime, note: str, send_at: int | None = None) -> None:
        with transaction(self.conn) as c:
            if send_at is None:
                c.execute("UPDATE outbox SET status=?, last_error=?, updated_at=? WHERE id=?",
                          (status.value, note, epoch(now), entry_id))
            else:
                c.execute("UPDATE outbox SET status=?, last_error=?, send_at=?, updated_at=? WHERE id=?",
                          (status.value, note, send_at, epoch(now), entry_id))

    def recover_stuck(self, now: datetime, older_than: timedelta = timedelta(minutes=10)) -> int:
        """Süreç `sending` sırasında çöktüyse kayıt takılı kalır. Mail gitti mi bilinmediği için
        yeniden göndermeyiz (çift mail riski); `failed` olarak işaretlenir, insan bakar."""
        with transaction(self.conn) as c:
            return c.execute(
                "UPDATE outbox SET status=?, last_error='gönderim yarıda kaldı, gidip gitmediği belirsiz', updated_at=? "
                "WHERE status=? AND updated_at<?",
                (OutboxStatus.FAILED.value, epoch(now), OutboxStatus.SENDING.value, epoch(now - older_than)),
            ).rowcount
