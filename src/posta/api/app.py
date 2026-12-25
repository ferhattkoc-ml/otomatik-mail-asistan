"""HTTP API (9.1, salt okunur). Giriş dışındaki her uç oturum ister.

Yollar ve alan adları İngilizcedir (API sözleşmesi); kullanıcıya dönük metinleri panel Türkçe kurar.
Yazma uçları (taslak onayı, devralma, katalog) sonraki adımlarda eklenir.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Callable

import secrets

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..mailqueue import MailQueue
from ..outbox import Outbox, OutboxEntry, OutboxKind, OutboxStatus
from ..request import RequestStatus
from ..store import SqliteConversationStore, SqliteRequestStore, conversation_to_dict
from .audit import AuditLog
from .auth import AdminAuth, AuthError, LockedOut

COOKIE = "posta_session"
MAX_LIST = 500


class StatusBody(BaseModel):
    status: RequestStatus


class LoginBody(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


def _outbox_dict(e: OutboxEntry) -> dict[str, object]:
    return {
        "id": e.id, "kind": e.kind.value, "status": e.status.value, "to": e.mail.to, "subject": e.mail.subject,
        "body": e.mail.body, "send_at": e.send_at, "reasons": e.reasons, "conversation": e.conv_key,
        "attempts": e.attempts, "last_error": e.last_error,
    }


def create_app(
    conn: sqlite3.Connection,
    auth_conn: sqlite3.Connection | None = None,
    *,
    cookie_secure: bool = True,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> FastAPI:
    """`conn`: iş verisi; `auth_conn`: kimlik verisi (verilmezse aynı dosyada, ayrı tablolarda)."""
    auth = AdminAuth(auth_conn or conn)
    audit = AuditLog(conn)
    requests_store, convs, outbox, queue = (SqliteRequestStore(conn), SqliteConversationStore(conn),
                                            Outbox(conn), MailQueue(conn))
    app = FastAPI(title="Posta Asistan API", version="0.1.0", docs_url=None, redoc_url=None,
                  openapi_url="/api/openapi.json")

    def current_user(request: Request, token: str | None = Cookie(default=None, alias=COOKIE)) -> str:
        user = auth.username_for(token, clock())
        if user is None:
            raise HTTPException(401, "oturum yok veya süresi doldu")
        return user

    def csrf_guard(token: str | None = Cookie(default=None, alias=COOKIE),
                   x_csrf_token: str | None = Header(default=None)) -> str:
        """Veri değiştiren uçlar: geçerli oturum + oturuma bağlı CSRF başlığı."""
        user = auth.username_for(token, clock())
        if user is None:
            raise HTTPException(401, "oturum yok veya süresi doldu")
        if not x_csrf_token or not secrets.compare_digest(x_csrf_token, auth.csrf_token(token or "")):
            raise HTTPException(403, "CSRF belirteci eksik veya geçersiz")
        return user

    # --- kimlik ---------------------------------------------------------

    @app.post("/api/login")
    def login(body: LoginBody, request: Request, response: Response) -> dict[str, object]:
        client = request.client.host if request.client else "unknown"
        try:
            session = auth.login(body.username, body.password, client, clock())
        except LockedOut as exc:
            raise HTTPException(429, "çok fazla başarısız deneme", headers={"Retry-After": str(exc.retry_after)})
        except AuthError:
            raise HTTPException(401, "kullanıcı adı veya parola hatalı")
        response.set_cookie(COOKIE, session.token, httponly=True, secure=cookie_secure, samesite="strict",
                            max_age=session.expires_at - int(clock().timestamp()), path="/")
        return {"username": body.username.strip()}

    @app.post("/api/logout", status_code=204)
    def logout(response: Response, token: str | None = Cookie(default=None, alias=COOKIE)) -> None:
        auth.logout(token)
        response.delete_cookie(COOKIE, path="/")

    @app.get("/api/me")
    def me(token: str | None = Cookie(default=None, alias=COOKIE), user: str = Depends(current_user)) -> dict[str, str]:
        return {"username": user, "csrf_token": auth.csrf_token(token or "")}

    # --- okuma uçları -----------------------------------------------------

    @app.get("/api/requests")
    def list_requests(status: RequestStatus | None = None, _: str = Depends(current_user)) -> list[dict]:
        return requests_store.list(status)[:MAX_LIST]

    @app.get("/api/requests/{key:path}")
    def get_request(key: str, _: str = Depends(current_user)) -> dict:
        found = requests_store.get(key)
        if found is None:
            raise HTTPException(404, "talep bulunamadı")
        return found

    @app.put("/api/requests/{key:path}/status")
    def set_request_status(key: str, body: StatusBody, user: str = Depends(csrf_guard)) -> dict:
        before = requests_store.get(key)
        if before is None:
            raise HTTPException(404, "talep bulunamadı")
        requests_store.set_status(key, body.status, clock())
        audit.add(clock(), user, "request.status", key, str(before["status"]), body.status.value)
        return requests_store.get(key) or {}

    def _outbox_action(entry_id: int, action: str, user: str, allowed_kind: OutboxKind, run) -> dict:
        entry = outbox.get(entry_id)
        if entry is None:
            raise HTTPException(404, "kayıt bulunamadı")
        if entry.kind is not allowed_kind or entry.status is not OutboxStatus.PENDING or not run(entry_id, clock()):
            raise HTTPException(409, "bu kayıt şu an bu işleme uygun değil")
        audit.add(clock(), user, action, f"outbox:{entry_id}", f"{entry.kind.value}/{entry.status.value}")
        return _outbox_dict(outbox.get(entry_id))  # type: ignore[arg-type]

    @app.post("/api/outbox/{entry_id}/approve")
    def approve_draft(entry_id: int, user: str = Depends(csrf_guard)) -> dict:
        """Taslağı onaylar; kuyruk işçisi (runner) bir sonraki turda gönderir."""
        return _outbox_action(entry_id, "outbox.approve", user, OutboxKind.DRAFT, outbox.approve)

    @app.post("/api/outbox/{entry_id}/discard")
    def discard_draft(entry_id: int, user: str = Depends(csrf_guard)) -> dict:
        return _outbox_action(entry_id, "outbox.discard", user, OutboxKind.DRAFT, outbox.discard)

    @app.post("/api/outbox/{entry_id}/cancel")
    def cancel_auto(entry_id: int, user: str = Depends(csrf_guard)) -> dict:
        """Gönderim zamanı gelmemiş otomatik cevabı iptal eder."""
        return _outbox_action(entry_id, "outbox.cancel", user, OutboxKind.AUTO, outbox.cancel)

    @app.get("/api/audit")
    def audit_log(limit: int = 50, _: str = Depends(current_user)) -> list[dict]:
        return audit.recent(limit)

    @app.get("/api/conversations/{key:path}")
    def get_conversation(key: str, _: str = Depends(current_user)) -> dict:
        conv = convs.get(key)
        if conv is None:
            raise HTTPException(404, "görüşme bulunamadı")
        return conversation_to_dict(conv)

    @app.get("/api/outbox")
    def list_outbox(status: OutboxStatus | None = None, kind: OutboxKind | None = None,
                    _: str = Depends(current_user)) -> list[dict]:
        rows = [e for e in outbox.list(status) if kind is None or e.kind is kind]
        return [_outbox_dict(e) for e in rows[-MAX_LIST:]]

    @app.get("/api/queue")
    def queue_counts(_: str = Depends(current_user)) -> dict[str, int]:
        return queue.counts()

    return app
