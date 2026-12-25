"""Kalıcı görüşme ve talep kayıtları (SQLite).

`SqliteConversationStore`, bellek içi `ConversationStore` ile aynı `get_or_create` arayüzünü
verir; fark, değişiklikten sonra `save` çağrılması gerektiğidir. Talepler panelin göreceği
düz sözlük (`Request.as_dict`) olarak saklanır; durum (yeni, arandı, ...) ayrı sütundadır ve
aynı görüşme için talep yeniden kaydedilince (yeni kalem geldi) insanın verdiği durum EZİLMEZ.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from .conversation import ContactInfo, Conversation, Owner, Stage, thread_key
from .db import epoch, transaction
from .models import Email
from .request import Request, RequestStatus


def conversation_to_dict(conv: Conversation) -> dict[str, object]:
    return {
        "key": conv.key,
        "contact": {"email": conv.contact.email, "name": conv.contact.name,
                    "phone": conv.contact.phone, "company": conv.contact.company},
        "stage": int(conv.stage),
        "quote_intent": conv.quote_intent,
        "message_ids": list(conv.message_ids),
        "auto_replies": conv.auto_replies,
        "contact_requests": conv.contact_requests,
        "offtopic_streak": conv.offtopic_streak,
        "owner": conv.owner.value,
        "owner_reason": conv.owner_reason,
    }


def conversation_from_dict(data: dict[str, object]) -> Conversation:
    contact = data["contact"]
    assert isinstance(contact, dict)
    return Conversation(
        key=str(data["key"]),
        contact=ContactInfo(**{k: str(contact.get(k, "")) for k in ("email", "name", "phone", "company")}),
        stage=Stage(int(data["stage"])),  # type: ignore[arg-type]
        quote_intent=bool(data["quote_intent"]),
        message_ids=[str(m) for m in data["message_ids"]],  # type: ignore[union-attr]
        auto_replies=int(data["auto_replies"]),  # type: ignore[arg-type]
        contact_requests=int(data["contact_requests"]),  # type: ignore[arg-type]
        offtopic_streak=int(data["offtopic_streak"]),  # type: ignore[arg-type]
        owner=Owner(data["owner"]),
        owner_reason=str(data["owner_reason"]),
    )


class SqliteConversationStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def get(self, key: str) -> Conversation | None:
        row = self.conn.execute("SELECT data FROM conversations WHERE key=?", (key,)).fetchone()
        return conversation_from_dict(json.loads(row["data"])) if row else None

    def get_or_create(self, email: Email) -> Conversation:
        key = thread_key(email)
        return self.get(key) or Conversation(key)

    def save(self, conv: Conversation, now: datetime) -> None:
        with transaction(self.conn) as c:
            c.execute(
                "INSERT INTO conversations(key, data, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (conv.key, json.dumps(conversation_to_dict(conv), ensure_ascii=False), epoch(now)),
            )

    def save_respecting_takeover(self, conv: Conversation, now: datetime) -> bool:
        """Hat işlerken ekip görüşmeyi devraldıysa devri ezmez: kayıttaki `insan` sahipliği korunur ve False döner
        (çağıran otomatik cevabı göndermez). Okuma ve yazma tek işlemde olduğu için panel ile yarış oluşmaz."""
        with transaction(self.conn) as c:
            row = c.execute("SELECT data FROM conversations WHERE key=?", (conv.key,)).fetchone()
            kept = True
            if row is not None and conv.owner is Owner.ASSISTANT:
                stored = conversation_from_dict(json.loads(row["data"]))
                if stored.owner is Owner.HUMAN:
                    conv.owner, conv.owner_reason, kept = stored.owner, stored.owner_reason, False
            c.execute(
                "INSERT INTO conversations(key, data, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (conv.key, json.dumps(conversation_to_dict(conv), ensure_ascii=False), epoch(now)),
            )
            return kept

    def update(self, key: str, change, now: datetime) -> Conversation | None:
        """Görüşmeyi tek işlemde okuyup değiştirir (`change(conv)`); yoksa None. Panelin devralma/geri verme
        eylemleri iki yazmanın birbirini ezmesine karşı bunu kullanır."""
        with transaction(self.conn) as c:
            row = c.execute("SELECT data FROM conversations WHERE key=?", (key,)).fetchone()
            if row is None:
                return None
            conv = conversation_from_dict(json.loads(row["data"]))
            change(conv)
            c.execute("UPDATE conversations SET data=?, updated_at=? WHERE key=?",
                      (json.dumps(conversation_to_dict(conv), ensure_ascii=False), epoch(now), key))
            return conv

    def __len__(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]


class SqliteRequestStore:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def save(self, request: Request, now: datetime) -> None:
        """Talebi kaydeder; varsa içerik güncellenir, insanın verdiği durum korunur."""
        t = epoch(now)
        data = json.dumps(request.as_dict(), ensure_ascii=False)
        with transaction(self.conn) as c:
            c.execute(
                "INSERT INTO requests(key, status, data, created_at, updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at",
                (request.key, request.status.value, data, epoch(datetime.combine(request.created, datetime.min.time()).replace(tzinfo=now.tzinfo)), t),
            )

    def get(self, key: str) -> dict[str, object] | None:
        row = self.conn.execute("SELECT status, data FROM requests WHERE key=?", (key,)).fetchone()
        return self._row(row) if row else None

    def list(self, status: RequestStatus | None = None) -> list[dict[str, object]]:
        if status is None:
            rows = self.conn.execute("SELECT status, data FROM requests ORDER BY created_at DESC, key").fetchall()
        else:
            rows = self.conn.execute(
                "SELECT status, data FROM requests WHERE status=? ORDER BY created_at DESC, key", (status.value,)
            ).fetchall()
        return [self._row(r) for r in rows]

    def set_status(self, key: str, status: RequestStatus, now: datetime) -> None:
        with transaction(self.conn) as c:
            cur = c.execute("UPDATE requests SET status=?, updated_at=? WHERE key=?",
                            (status.value, epoch(now), key))
            if not cur.rowcount:
                raise KeyError(key)

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, object]:
        data = json.loads(row["data"])
        data["status"] = row["status"]  # durumun tek kaynağı sütun
        return data
