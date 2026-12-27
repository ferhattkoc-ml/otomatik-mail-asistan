"""HTTP API (9.1, salt okunur). Giriş dışındaki her uç oturum ister.

Yollar ve alan adları İngilizcedir (API sözleşmesi); kullanıcıya dönük metinleri panel Türkçe kurar.
Yazma uçları (taslak onayı, devralma, katalog) sonraki adımlarda eklenir.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from typing import Callable

import secrets

from fastapi import BackgroundTasks, Cookie, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from .. import company_info, learning, measure
from .. import quote as quote_mod
from ..customer_prices import CustomerPrices, PriceError
from .. import web_form
from ..catalog_manager import CatalogUpdateError, ManagedCatalog, MAX_UPLOAD_BYTES
from ..catalog_sync import (CatalogSync, KINDS, SourceFetcher, SyncError, SyncService, new_token, parse_webhook_body, token_digest,
                            validate_config, _default_get, _resolve)
from ..connector import (ConnectorConfig, ConnectorError, ConnectorService, PASSWORD_OPTION, ensure_data, list_connectors, load_connector,
                         preview as connector_preview, read_schema)
from ..program_template import TemplateError, apply_template, get_template as get_program_template, list_templates as list_program_templates
from ..sql_mapping import MappingError, build_products, build_stock, guess_products, guess_stock
from ..handoff import give_back, take_over
from ..mailbox import SmtpSender, check_mailbox
from ..oauth import OAuthError, OAuthStates, PROVIDERS, authorization_url, pkce_pair
from ..health import WorkerStatus
from ..mail_io import OutgoingMail
from ..mailqueue import MailQueue
from ..reply import make_message_id
from ..templates import Templates, load_templates
from ..notifications import Notifier, validate_webhook_url
from ..memory import DEFAULT_MEMORY_DAYS, CustomerMemory
from ..memory import validate_days as validate_memory_days
from ..retention import DEFAULT_DAYS, Retention, validate_days
from ..outbox import Outbox, OutboxEntry, OutboxKind, OutboxStatus
from ..policy import AutoSendSettings
from ..model_catalog import CATALOG_UPDATED, catalog_for_panel, live_models
from ..providers import ProviderError, Transport, available_providers, check_connection, make_client
from ..request import RequestStatus
from ..settings_store import SecretsUnavailable, SettingsStore
from ..stats import OutcomeLog, PriceTable, SqliteUsageLog
from ..stock_layer import StockStore
from ..store import SqliteConversationStore, SqliteRequestStore, conversation_to_dict
from .audit import AuditLog
from .claims import Claims, Locked
from . import permissions
from .auth import CODE_MINUTES, AdminAuth, AuthError, LockedOut, Principal, SetupError

COOKIE = "posta_session"
MAX_LIST = 500
INCOMING_PREVIEW_CHARS = 4000  # panelde gösterilen gelen mail metni üst sınırı


class InfoTopicBody(BaseModel):
    id: str = Field(default="", max_length=30)
    question: str = Field(max_length=company_info.MAX_QUESTION)
    answer: str = Field(default="", max_length=company_info.MAX_ANSWER)


class CompanyInfoBody(BaseModel):
    topics: list[InfoTopicBody] = Field(max_length=company_info.MAX_TOPICS)


class WebFormBody(BaseModel):
    name: str = Field(default="", max_length=200)
    email: str = Field(max_length=300)
    message: str = Field(max_length=20000)
    website: str = Field(default="", max_length=200)  # gizli tuzak alanı: insan doldurmaz


class WebFormSettingsBody(BaseModel):
    enabled: bool
    origins: list[str] = Field(default_factory=list, max_length=100)


class QuoteSettingsBody(BaseModel):
    validity_days: int = Field(ge=1, le=90)


class CustomerPriceBody(BaseModel):
    name: str = Field(max_length=200)
    matches: list[str] = Field(max_length=200)
    discount: str = Field(default="", max_length=10)
    prices_text: str = Field(default="", max_length=400_000)


class BodyEdit(BaseModel):
    body: str = Field(min_length=1, max_length=20000)


class StatusBody(BaseModel):
    status: RequestStatus


class ApplyBody(BaseModel):
    fingerprint: str = Field(max_length=64)
    accept_errors: bool = False


class RollbackBody(BaseModel):
    version_id: int


class MaintenanceBody(BaseModel):
    on: bool


class ItemAddBody(BaseModel):
    values: dict[str, str] = Field(max_length=30)


class ItemEditBody(BaseModel):
    stock: str | None = Field(default=None, max_length=30)
    price: str | None = Field(default=None, max_length=30)


class BulkChange(BaseModel):
    code: str = Field(max_length=100)
    stock: str | None = Field(default=None, max_length=30)
    price: str | None = Field(default=None, max_length=30)


class BulkEditBody(BaseModel):
    changes: list[BulkChange] = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=120)


class LowStockBody(BaseModel):
    threshold: int = Field(ge=0, le=1_000_000)


class PriceBody(BaseModel):
    input_per_mtok: str = Field(max_length=20)
    output_per_mtok: str = Field(max_length=20)
    cached_per_mtok: str | None = Field(default=None, max_length=20)
    currency: str = Field(default="USD", max_length=5)


class ProviderBody(BaseModel):
    provider: str = Field(max_length=30)
    model: str = Field(max_length=100)
    base_url: str = Field(default="", max_length=200)
    effort: str = Field(default="off", max_length=10)


class LayerRow(BaseModel):
    provider: str = Field(default="", max_length=30)
    model: str = Field(default="", max_length=100)
    effort: str = Field(default="", max_length=10)


class LayersBody(BaseModel):
    layers: dict[str, LayerRow]


class ApiKeyBody(BaseModel):
    api_key: str = Field(max_length=512)


class PasswordBody(BaseModel):
    current: str = Field(max_length=256)
    new: str = Field(max_length=256)


class NewUserBody(BaseModel):
    username: str = Field(max_length=64)
    role: str = Field(default="operator", max_length=20)
    role_id: int | None = Field(default=None, ge=1)  # özel rol verilirse `role` yok sayılır
    email: str = Field(default="", max_length=254)


class ForgotBody(BaseModel):
    email: str = Field(max_length=254)


class ResetBody(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=32)
    new: str = Field(max_length=256)


class RoleBody(BaseModel):
    name: str = Field(max_length=permissions.MAX_NAME)
    description: str = Field(default="", max_length=permissions.MAX_DESCRIPTION)
    permissions: dict[str, str] = Field(max_length=32)


class UserUpdateBody(BaseModel):
    email: str | None = Field(default=None, max_length=254)
    role: str | None = Field(default=None, max_length=20)
    role_id: int | None = Field(default=None, ge=1)
    active: bool | None = None


class MailboxBody(BaseModel):
    imap_host: str = Field(max_length=253)
    smtp_host: str = Field(max_length=253)
    username: str = Field(max_length=254)
    password: str = Field(default="", max_length=256)  # boşsa kayıtlı parola korunur
    from_address: str = Field(default="", max_length=254)
    from_name: str = Field(default="", max_length=100)
    imap_port: int = 993
    smtp_port: int = 465
    folder: str = Field(default="INBOX", max_length=100)
    company_name: str = Field(default="", max_length=100)  # cevaplarda "Firma adı" olarak geçer


class OAuthBody(BaseModel):
    provider: str = Field(max_length=20)
    client_id: str = Field(max_length=300)
    client_secret: str = Field(default="", max_length=500)  # boşsa kayıtlı sır korunur
    tenant: str = Field(default="organizations", max_length=100)
    public_url: str = Field(max_length=300)
    username: str = Field(max_length=254)                    # bağlanacak posta kutusunun adresi
    company_name: str = Field(default="", max_length=100)


class CatalogSyncBody(BaseModel):
    kind: str = Field(max_length=20)
    location: str = Field(default="", max_length=1000)
    query: str = Field(default="", max_length=2000)
    json_path: str = Field(default="", max_length=100)
    interval_minutes: int = 60
    auto_apply: bool = False
    auth_header: str = Field(default="", max_length=500)   # örn. "Bearer xyz"; şifreli saklanır, ekrana dönmez


class ConnectorBody(BaseModel):
    name: str = Field(max_length=40)
    options: dict[str, str] = Field(default_factory=dict)
    products_every: int = 60
    stock_every: int = 5
    stock_max_age: int = 15
    auto_apply: bool = False
    password: str = Field(default="", max_length=500)   # şifreli saklanır, ekrana dönmez; boşsa kayıtlı parola korunur


class ConnectorTemplateBody(ConnectorBody):
    template: str = Field(max_length=40)


class ConnectorBuildBody(ConnectorBody):
    products: dict | None = None   # {"table": anahtar, "columns": {katalog_sütunu: {"column": kaynak} | {"value": sabit}}}
    stock: dict | None = None      # {"table": anahtar, "code": sütun, "quantity": sütun, "reserved": sütun | null}


class StockDisplayBody(BaseModel):
    mode: str = Field(max_length=20)
    low: float = Field(default=10, gt=0, le=1e9)


class ConnectorRunBody(BaseModel):
    part: str = Field(pattern="^(stock|products)$")


class RetentionBody(BaseModel):
    days: int = Field(ge=1, le=3650)


class ForgetBody(BaseModel):
    email: str = Field(max_length=254)


class WeeklyBody(BaseModel):
    enabled: bool


class WebhookBody(BaseModel):
    url: str = Field(max_length=512)


class AssigneeBody(BaseModel):
    assignee: str = Field(default="", max_length=64)


class TakeOverBody(BaseModel):
    reason: str = Field(default="ekip devraldı", max_length=100)


class LoginBody(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


DEFAULT_TEMPLATES = Path(__file__).resolve().parents[3] / "templates" / "tr.yaml"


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
    catalog: ManagedCatalog | None = None,
    templates: Templates | None = None,
    master_key: str | None = None,
    provider_transport: Transport | None = None,
    oauth_transport: Transport | None = None,
    sync_http_get=None,
    sync_resolve=None,
    mailbox_imap=None,
    mailbox_smtp=None,
    code_sender_factory=None,
    environ: dict[str, str] | None = None,
    cookie_secure: bool = True,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> FastAPI:
    """`conn`: iş verisi; `auth_conn`: kimlik verisi (verilmezse aynı dosyada, ayrı tablolarda)."""
    auth = AdminAuth(auth_conn or conn)
    audit = AuditLog(conn)
    claims = Claims(conn)
    cust_prices = CustomerPrices(conn)
    form_guard = web_form.FormGuard(conn)
    requests_store, convs, outbox, queue = (SqliteRequestStore(conn), SqliteConversationStore(conn),
                                            Outbox(conn), MailQueue(conn))
    app = FastAPI(title="Posta Asistan API", version="0.1.0", docs_url=None, redoc_url=None,
                  openapi_url="/api/openapi.json")

    def _principal(token: str | None) -> Principal:
        p = auth.principal_for(token, clock())
        if p is None:
            raise HTTPException(401, "oturum yok veya süresi doldu")
        return p

    def _active_principal(token: str | None) -> Principal:
        p = _principal(token)
        if p.must_change:  # geçici parolayla yalnız parola değiştirilebilir
            raise HTTPException(403, "parola değiştirilmeli", headers={"X-Password-Change": "required"})
        return p

    def _csrf_ok(token: str | None, header: str | None) -> None:
        if not header or not secrets.compare_digest(header, auth.csrf_token(token or "")):
            raise HTTPException(403, "CSRF belirteci eksik veya geçersiz")

    def _authorize(p, request: Request, admin_endpoint: bool) -> None:
        """Yönetici her şeyi yapar. Yerleşik operatör eski kuralla çalışır (yönetici uçları kapalı). Özel rol: alan izinleri."""
        if p.is_admin:
            return
        if not p.custom:
            if admin_endpoint:
                raise HTTPException(403, "bu işlem için yönetici yetkisi gerekir")
            return
        if not permissions.allows(p.perms, request.url.path, request.method):
            raise HTTPException(403, "bu işlem için rolünüzün yetkisi yok")

    def current_user(request: Request, token: str | None = Cookie(default=None, alias=COOKIE)) -> str:
        p = _active_principal(token)
        _authorize(p, request, False)
        return p.username

    def csrf_guard(request: Request, token: str | None = Cookie(default=None, alias=COOKIE),
                   x_csrf_token: str | None = Header(default=None)) -> str:
        """Veri değiştiren uçlar: geçerli oturum + oturuma bağlı CSRF başlığı."""
        p = _active_principal(token)
        _authorize(p, request, False)
        _csrf_ok(token, x_csrf_token)
        return p.username

    def admin_read(request: Request, token: str | None = Cookie(default=None, alias=COOKIE)) -> str:
        p = _active_principal(token)
        _authorize(p, request, True)
        return p.username

    def admin_guard(request: Request, token: str | None = Cookie(default=None, alias=COOKIE),
                    x_csrf_token: str | None = Header(default=None)) -> str:
        """Yönetici uçları: kullanıcılar, ayarlar, katalog, fiyatlar. Özel rol yalnız izin verilen alanlarda geçer."""
        p = _active_principal(token)
        _authorize(p, request, True)
        _csrf_ok(token, x_csrf_token)
        return p.username

    def admin_only(token: str | None = Cookie(default=None, alias=COOKIE),
                   x_csrf_token: str | None = Header(default=None)) -> str:
        """Yalnız gerçek yönetici (özel rol bile geçemez): kullanıcı ve rol yönetimi."""
        p = _active_principal(token)
        if not p.is_admin:
            raise HTTPException(403, "bu işlem için yönetici yetkisi gerekir")
        _csrf_ok(token, x_csrf_token)
        return p.username

    def admin_only_read(token: str | None = Cookie(default=None, alias=COOKIE)) -> str:
        p = _active_principal(token)
        if not p.is_admin:
            raise HTTPException(403, "bu işlem için yönetici yetkisi gerekir")
        return p.username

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

    # --- e-posta kodu: parolamı unuttum ve davet --------------------------------

    def _code_sender():
        """Panelde bağlı posta kutusundan gönderen; kutu yoksa ya da anahtar okunamıyorsa None."""
        try:
            config = settings.mailbox_config(oauth_transport=oauth_transport, clock=clock)
        except Exception:  # noqa: BLE001 — kutu okunamıyorsa özellik kapalı sayılır
            return None
        if config is None:
            return None
        if code_sender_factory is not None:
            return config, code_sender_factory(config)
        return config, SmtpSender(config, mailbox_smtp) if mailbox_smtp else SmtpSender(config)

    def _send_code(email: str, code: str, *, invite: bool, username: str = "") -> bool:
        made = _code_sender()
        if made is None:
            return False
        config, sender = made
        firm = settings.get("company_name", "") or "Posta Asistan"
        if invite:
            subject = f"{firm} paneline davet"
            body = (f"Merhaba,\n\n{firm} Posta Asistan paneline davet edildiniz. Kullanıcı adınız: {username}\n\n"
                    f"Parolanızı belirlemek için giriş sayfasında \"Parolamı unuttum\" bağlantısını açın, bu e-posta adresini "
                    f"ve aşağıdaki kodu girin:\n\n    {code}\n\nKod {CODE_MINUTES} dakika geçerlidir ve bir kez kullanılır.\n")
        else:
            subject = f"{firm} panel parola kodu"
            body = (f"Merhaba,\n\nPanel parolanızı sıfırlamak için kodunuz:\n\n    {code}\n\n"
                    f"Kod {CODE_MINUTES} dakika geçerlidir ve bir kez kullanılır. Bu isteği siz yapmadıysanız bu maili "
                    f"yok sayın; parolanız değişmez.\n")
        domain = config.sender_address.rsplit("@", 1)[-1]
        mail = OutgoingMail(to=email, subject=subject, body=body, message_id=make_message_id(domain),
                            headers={"Auto-Submitted": "auto-generated"})
        try:
            sender.send(mail)
        except Exception:  # noqa: BLE001 — gönderim hatası dışarıya sızdırılmaz
            return False
        return True

    @app.get("/api/login/options")
    def login_options() -> dict[str, bool]:
        """Giriş sayfası "Parolamı unuttum" akışını gösterip göstermeyeceğine buradan karar verir."""
        return {"reset_by_mail": _code_sender() is not None}

    @app.post("/api/password/forgot")
    def forgot_password(body: ForgotBody, background: BackgroundTasks) -> dict[str, bool]:
        """Adres kayıtlı olsun olmasın aynı cevap döner; gönderim arka planda yapılır (süre farkından adres sızmasın)."""
        if _code_sender() is None:
            raise HTTPException(409, "e-posta ile sıfırlama kapalı; yöneticinize başvurun")
        issued = auth.issue_code(body.email, clock())
        if issued is not None:
            code, username = issued
            address = body.email.strip()

            def deliver() -> None:
                if _send_code(address, code, invite=False, username=username):
                    audit.add(clock(), username, "user.code", username, "", "parola kodu gönderildi")

            background.add_task(deliver)
        return {"ok": True}

    @app.post("/api/password/reset", status_code=204)
    def reset_password_with_code(body: ResetBody, request: Request) -> None:
        client = request.client.host if request.client else "unknown"
        try:
            username = auth.reset_with_code(body.email, body.code, body.new, client, clock())
        except LockedOut as exc:
            raise HTTPException(429, "çok fazla başarısız deneme", headers={"Retry-After": str(exc.retry_after)})
        except AuthError:
            raise HTTPException(422, "kod hatalı veya süresi dolmuş")
        except SetupError as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), username, "user.password", username, "", "kodla belirlendi")

    @app.post("/api/logout", status_code=204)
    def logout(response: Response, token: str | None = Cookie(default=None, alias=COOKIE)) -> None:
        auth.logout(token)
        response.delete_cookie(COOKIE, path="/")

    @app.get("/api/me")
    def me(token: str | None = Cookie(default=None, alias=COOKIE)) -> dict[str, object]:
        p = _principal(token)
        role = "custom" if p.custom else p.role
        return {"username": p.username, "role": role, "role_name": p.role_name, "must_change": p.must_change,
                "email": auth.email_of(p.username), "csrf_token": auth.csrf_token(token or ""),
                "permissions": permissions.effective(p.role, p.role_id, p.perms)}

    @app.put("/api/me/password", status_code=204)
    def change_own_password(body: PasswordBody, token: str | None = Cookie(default=None, alias=COOKIE),
                            x_csrf_token: str | None = Header(default=None)) -> None:
        p = _principal(token)
        _csrf_ok(token, x_csrf_token)
        try:
            auth.change_password(p.username, body.current, body.new, keep_token=token)
        except AuthError:
            raise HTTPException(422, "mevcut parola hatalı")
        except SetupError as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), p.username, "user.password", p.username, "", "değiştirildi")

    # --- kullanıcı yönetimi (yalnız yönetici) -----------------------------------

    def _user_dict(u) -> dict[str, object]:
        return {"username": u.username, "role": "custom" if u.role_id is not None else u.role, "role_id": u.role_id,
                "role_name": u.role_name, "active": u.active, "must_change": u.must_change, "email": u.email}

    def _users_guarded(fn):
        try:
            return fn()
        except SetupError as exc:
            raise HTTPException(409 if "bulunamadı" not in str(exc) else 404, str(exc))

    @app.get("/api/users")
    def list_users(_: str = Depends(admin_only_read)) -> list[dict]:
        return [_user_dict(u) for u in auth.list_users()]

    @app.post("/api/users", status_code=201)
    def create_user(body: NewUserBody, user: str = Depends(admin_only)) -> dict:
        """Adres verilmişse ve posta kutusu bağlıysa davet kodu o adrese gider; aksi halde geçici parola yalnız bu cevapta
        döner (bir daha gösterilemez)."""
        temp = _users_guarded(lambda: auth.create_user(body.username, body.role, clock(), body.email, body.role_id))
        name = body.username.strip()
        audit.add(clock(), user, "user.create", name, "", f"rol #{body.role_id}" if body.role_id else body.role)
        if body.email.strip():
            issued = auth.issue_code(body.email, clock())
            if issued and _send_code(body.email.strip(), issued[0], invite=True, username=name):
                audit.add(clock(), user, "user.invite", name, "", "davet kodu gönderildi")
                return {"username": name, "role": body.role, "email": body.email.strip(), "invited": True}
        return {"username": name, "role": body.role, "email": body.email.strip(), "invited": False,
                "temporary_password": temp}

    @app.put("/api/users/{username}")
    def update_user(username: str, body: UserUpdateBody, user: str = Depends(admin_only)) -> list[dict]:
        if body.email is not None:
            _users_guarded(lambda: auth.set_email(username, body.email))
            audit.add(clock(), user, "user.email", username, "", "ayarlandı" if body.email.strip() else "kaldırıldı")
        if body.role is not None or body.role_id is not None:
            _users_guarded(lambda: auth.set_role(username, body.role or "operator", body.role_id))
            audit.add(clock(), user, "user.role", username, "", f"rol #{body.role_id}" if body.role_id else body.role)
        if body.active is not None:
            if username.lower() == user.lower() and not body.active:
                raise HTTPException(409, "kendi hesabınızı kapatamazsınız")
            _users_guarded(lambda: auth.set_active(username, body.active))
            audit.add(clock(), user, "user.active", username, "", "açık" if body.active else "kapalı")
        return [_user_dict(u) for u in auth.list_users()]

    @app.post("/api/users/{username}/reset")
    def reset_user_password(username: str, user: str = Depends(admin_only)) -> dict:
        temp = _users_guarded(lambda: auth.reset_password(username))
        audit.add(clock(), user, "user.reset", username, "", "geçici parola verildi")
        return {"username": username, "temporary_password": temp}

    # --- roller ve yetkiler (yalnız yönetici) -----------------------------------

    @app.get("/api/roles")
    def list_roles(_: str = Depends(admin_only_read)) -> dict:
        users = auth.list_users()
        admins = sum(1 for u in users if u.role == "admin")
        ops = sum(1 for u in users if u.role == "operator" and u.role_id is None)
        builtin = [
            {"id": None, "key": "admin", "name": "Yönetici", "description": "Her şeyi yapar: ayarlar, kullanıcılar, katalog dahil.",
             "builtin": True, "permissions": {k: "edit" for k in permissions.AREA_KEYS}, "user_count": admins},
            {"id": None, "key": "operator", "name": "Operatör", "description": "Müşteri taleplerine, giden maillere ve müşterilere bakar; ayarlara giremez.",
             "builtin": True, "permissions": dict(permissions.OPERATOR_PRESET), "user_count": ops},
        ]
        return {"areas": permissions.describe_areas(), "roles": builtin + [dict(r, builtin=False) for r in auth.list_roles()]}

    def _roles_guarded(fn):
        try:
            return fn()
        except SetupError as exc:
            msg = str(exc)
            raise HTTPException(404 if "böyle bir rol yok" in msg else 409, msg)

    @app.post("/api/roles", status_code=201)
    def create_role(body: RoleBody, user: str = Depends(admin_only)) -> dict:
        rid = _roles_guarded(lambda: auth.create_role(body.name, body.description, body.permissions, clock()))
        audit.add(clock(), user, "role.create", body.name.strip(), "", f"{len(body.permissions)} alan")
        return {"id": rid}

    @app.put("/api/roles/{role_id}")
    def update_role(role_id: int, body: RoleBody, user: str = Depends(admin_only)) -> dict:
        _roles_guarded(lambda: auth.update_role(role_id, body.name, body.description, body.permissions))
        audit.add(clock(), user, "role.update", body.name.strip(), "", f"{len(body.permissions)} alan")
        return {"id": role_id}

    @app.delete("/api/roles/{role_id}", status_code=204)
    def delete_role(role_id: int, user: str = Depends(admin_only)) -> None:
        _roles_guarded(lambda: auth.delete_role(role_id))
        audit.add(clock(), user, "role.delete", f"rol #{role_id}", "", "silindi")

    # --- okuma uçları -----------------------------------------------------

    def _lock_rule(key: str, user: str, client: str) -> None:
        """Başkasının geçerli düzenleme kilidi varsa veri değiştirme reddedilir (423)."""
        try:
            claims.require_free_or_mine(key, user, client[:64], clock())
        except Locked as exc:
            raise HTTPException(423, f"Bu kaydı şu an {exc.holder} düzenliyor", headers={"X-Lock-Holder": exc.holder})

    @app.get("/api/requests")
    def list_requests(status: RequestStatus | None = None, _: str = Depends(current_user)) -> list[dict]:
        who = claims.assignees()
        owners = {}
        rows = requests_store.list(status)[:MAX_LIST]
        for r in rows:
            conv = convs.get(str(r["key"]))
            owners[r["key"]] = conv.owner.value if conv else "asistan"
        return [{**r, "assignee": who.get(str(r["key"]), ""), "owner": owners[r["key"]]} for r in rows]

    def _quote_for(key: str) -> tuple[dict, quote_mod.Quote]:
        found = requests_store.get(key)
        if found is None:
            raise HTTPException(404, "talep bulunamadı")
        if catalog is None:
            raise HTTPException(409, "katalog tanımlı değil")
        company = settings.get("company_name", "").strip()
        if not company:
            raise HTTPException(409, "önce Ayarlar bölümünden firma adını yazın")
        tpl = templates or load_templates(catalog.profile.template_path or DEFAULT_TEMPLATES)
        return found, quote_mod.prepare(found, catalog, catalog.profile, tpl, company=company, today=clock().date(), prices=cust_prices,
                                                                           validity_days=_validity_days())

    @app.get("/api/requests/{key:path}/quote")
    def preview_quote(key: str, _: str = Depends(current_user)) -> dict:
        """Teklif metnini ve rakamlarını kataloğa göre hesaplar; hiçbir şey kaydetmez."""
        found, quote = _quote_for(key)
        return {**quote.as_dict(), "to": (found.get("contact") or {}).get("email", "")}

    @app.post("/api/requests/{key:path}/quote")
    def create_quote_draft(key: str, user: str = Depends(csrf_guard), x_client_id: str = Header(default="")) -> dict:
        """Teklifi onay bekleyen taslak olarak kuyruğa koyar. Gönderim yalnız taslak onaylanınca olur."""
        _lock_rule(key, user, x_client_id)
        found, quote = _quote_for(key)
        if str(found["status"]) == RequestStatus.CLOSED.value:
            raise HTTPException(409, "kapanmış talebe teklif hazırlanmaz")
        if not quote.ok:
            raise HTTPException(409, "teklif kurulamadı: " + "; ".join(quote.problems))
        to = str((found.get("contact") or {}).get("email", "")).strip().lower()
        if "@" not in to or any(c in to for c in " <>\r\n,;"):
            raise HTTPException(409, "müşterinin geçerli e-posta adresi yok")
        entries = [e for e in outbox.list() if e.conv_key == key]
        if any(e.kind is OutboxKind.DRAFT and e.status is OutboxStatus.PENDING and quote_mod.MARKER in e.reasons for e in entries):
            raise HTTPException(409, "bu talep için onay bekleyen bir teklif taslağı zaten var")
        mailbox = settings.mailbox_values() or {}
        sender = str(mailbox.get("sender_address") or mailbox.get("username") or "")
        domain = sender.rsplit("@", 1)[1] if "@" in sender else "local.invalid"
        last = max(entries, key=lambda e: e.id, default=None)
        refs = [r for r in (key, last.mail.message_id if last else "") if r]
        headers = {"To": to, "Subject": last.mail.subject if last else "Teklifiniz", "References": " ".join(dict.fromkeys(refs))}
        message_id = make_message_id(domain)
        headers["In-Reply-To"] = refs[-1]
        headers["Message-ID"] = message_id
        mail = OutgoingMail(to=to, subject=headers["Subject"], body=quote.text, headers=headers, message_id=message_id)
        entry_id = outbox.add_draft(mail, clock(), [quote_mod.MARKER, "tutarlar katalogdan hesaplandı: göndermeden önce kontrol edin", *quote.warnings], conv_key=key)
        audit.add(clock(), user, "request.quote", key, "", f"taslak:{entry_id}")
        return {"outbox_id": entry_id, **quote.as_dict()}

    @app.get("/api/requests/{key:path}")
    def get_request(key: str, _: str = Depends(current_user)) -> dict:
        found = requests_store.get(key)
        if found is None:
            raise HTTPException(404, "talep bulunamadı")
        return found

    @app.put("/api/requests/{key:path}/status")
    def set_request_status(key: str, body: StatusBody, user: str = Depends(csrf_guard),
                           x_client_id: str = Header(default="")) -> dict:
        _lock_rule(key, user, x_client_id)
        before = requests_store.get(key)
        if before is None:
            raise HTTPException(404, "talep bulunamadı")
        requests_store.set_status(key, body.status, clock())
        audit.add(clock(), user, "request.status", key, str(before["status"]), body.status.value)
        return requests_store.get(key) or {}

    def _validity_days() -> int:
        try:
            return min(max(int(settings.get("quote_validity_days", "") or quote_mod.QUOTE_VALIDITY_DAYS), 1), 90)
        except ValueError:
            return quote_mod.QUOTE_VALIDITY_DAYS

    @app.get("/api/quote-settings")
    def get_quote_settings(_: str = Depends(admin_read)) -> dict:
        return {"validity_days": _validity_days(), "default": quote_mod.QUOTE_VALIDITY_DAYS}

    @app.put("/api/quote-settings")
    def put_quote_settings(body: QuoteSettingsBody, user: str = Depends(admin_guard)) -> dict:
        old = _validity_days()
        settings.put("quote_validity_days", str(body.validity_days))
        audit.add(clock(), user, "settings.quote", "validity_days", str(old), str(body.validity_days))
        return get_quote_settings(user)

    # --- web formu kanalı (Aşama 7) -------------------------------------------------------------------

    def _form_settings() -> dict:
        try:
            origins = json.loads(settings.get("web_form_origins", "[]") or "[]")
        except ValueError:
            origins = []
        return {"enabled": settings.get("web_form_enabled", "") == "1", "origins": origins if isinstance(origins, list) else []}

    @app.get("/api/web-form-settings")
    def get_web_form_settings(_: str = Depends(admin_read)) -> dict:
        return _form_settings()

    @app.put("/api/web-form-settings")
    def put_web_form_settings(body: WebFormSettingsBody, user: str = Depends(admin_guard)) -> dict:
        try:
            origins = web_form.normalize_origins(body.origins)
        except web_form.FormError as exc:
            raise HTTPException(422, str(exc)) from None
        if body.enabled and not origins:
            raise HTTPException(422, "formu açmak için en az bir site adresi yazın")
        old = _form_settings()
        settings.put("web_form_enabled", "1" if body.enabled else "0")
        settings.put("web_form_origins", json.dumps(origins))
        audit.add(clock(), user, "settings.web_form", "web_form", "açık" if old["enabled"] else "kapalı", "açık" if body.enabled else "kapalı")
        return _form_settings()

    def _cors(origin: str | None) -> dict[str, str]:
        return {"Access-Control-Allow-Origin": origin, "Vary": "Origin"} if origin else {"Vary": "Origin"}

    def _form_origin(request: Request) -> str | None:
        """Form açık değilse 404, Origin tanımlı değilse 403. Origin başlığı olmayan (tarayıcı dışı) istek reddedilir."""
        cfg = _form_settings()
        if not cfg["enabled"]:
            raise HTTPException(404, "form kapalı")
        origin = (request.headers.get("origin") or "").strip().lower().rstrip("/")
        if origin not in cfg["origins"]:
            raise HTTPException(403, "bu siteden gönderim kabul edilmiyor")
        return origin

    @app.options("/api/public/web-form")
    def web_form_preflight(request: Request) -> Response:
        origin = _form_origin(request)
        return Response(status_code=204, headers={**_cors(origin), "Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Content-Type",
                                                  "Access-Control-Max-Age": "600"})

    @app.post("/api/public/web-form")
    def web_form_submit(body: WebFormBody, request: Request) -> Response:
        origin = _form_origin(request)
        headers = _cors(origin)
        now = clock()
        ip = request.client.host if request.client else ""
        if not form_guard.allow(ip, now):
            return Response(json.dumps({"detail": "çok sık gönderim; lütfen biraz sonra tekrar deneyin"}), 429, headers=headers, media_type="application/json")
        if body.website.strip():  # bot: kabul edilmiş gibi yanıtla, at
            return Response(json.dumps({"ok": True}), 200, headers=headers, media_type="application/json")
        try:
            mail = web_form.build_email(body.name, body.email, body.message)
        except web_form.FormError as exc:
            return Response(json.dumps({"detail": str(exc)}), 422, headers=headers, media_type="application/json")
        queue.enqueue(mail, now)
        return Response(json.dumps({"ok": True}), 200, headers=headers, media_type="application/json")

    # --- müşteriye özel fiyat (yalnız yönetici) -------------------------------------------------------

    def _known_codes() -> set[str] | None:
        return {i.code for i in catalog.items()} if catalog is not None else None

    def _save_customer(customer_id: int | None, body: CustomerPriceBody, user: str, action: str) -> dict:
        try:
            saved = cust_prices.save(customer_id, name=body.name, matches=body.matches, discount=body.discount,
                                     prices_text=body.prices_text, known_codes=_known_codes(), now=clock())
        except PriceError as exc:
            raise HTTPException(422, str(exc)) from None
        except KeyError:
            raise HTTPException(404, "müşteri tanımı bulunamadı") from None
        audit.add(clock(), user, action, f"customer_price:{saved.id}", "", f"{len(saved.matches)} eşleşme, {len(saved.prices)} özel fiyat")
        return saved.as_dict()

    @app.get("/api/customer-prices")
    def list_customer_prices(_: str = Depends(admin_read)) -> list[dict]:
        return [c.as_dict() for c in cust_prices.list()]

    @app.post("/api/customer-prices")
    def create_customer_price(body: CustomerPriceBody, user: str = Depends(admin_guard)) -> dict:
        return _save_customer(None, body, user, "customer_price.create")

    @app.put("/api/customer-prices/{customer_id}")
    def update_customer_price(customer_id: int, body: CustomerPriceBody, user: str = Depends(admin_guard)) -> dict:
        return _save_customer(customer_id, body, user, "customer_price.update")

    @app.delete("/api/customer-prices/{customer_id}")
    def delete_customer_price(customer_id: int, user: str = Depends(admin_guard)) -> dict:
        if not cust_prices.delete(customer_id):
            raise HTTPException(404, "müşteri tanımı bulunamadı")
        audit.add(clock(), user, "customer_price.delete", f"customer_price:{customer_id}", "", "silindi")
        return {"deleted": customer_id}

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
        result = _outbox_action(entry_id, "outbox.approve", user, OutboxKind.DRAFT, outbox.approve)
        entry = outbox.get(entry_id)
        if entry is not None and quote_mod.MARKER in entry.reasons and entry.conv_key:
            card = requests_store.get(entry.conv_key)
            try:  # teklif onaylandı: talep kartı "teklif verildi" olur (sipariş onaylanmış ya da kapanmış kart geri alınmaz)
                if card is not None and str(card["status"]) in (RequestStatus.ORDERED.value, RequestStatus.CLOSED.value):
                    raise KeyError(entry.conv_key)
                requests_store.set_status(entry.conv_key, RequestStatus.QUOTED, clock())
                audit.add(clock(), user, "request.status", entry.conv_key, "", RequestStatus.QUOTED.value)
            except KeyError:
                pass
        return result

    @app.put("/api/outbox/{entry_id}/body")
    def edit_draft(entry_id: int, body: BodyEdit, user: str = Depends(csrf_guard)) -> dict:
        """Onay bekleyen taslağın metnini değiştirir. Müşteriye ne gideceğine insan karar verir; sayıları kendisi kontrol eder."""
        entry = outbox.get(entry_id)
        if entry is None:
            raise HTTPException(404, "kayıt bulunamadı")
        text = "\n".join(line.rstrip() for line in body.body.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
        if not text:
            raise HTTPException(422, "metin boş olamaz")
        if entry.kind is not OutboxKind.DRAFT or entry.status is not OutboxStatus.PENDING or not outbox.edit_body(entry_id, text, clock()):
            raise HTTPException(409, "bu kayıt şu an düzenlenemez")
        audit.add(clock(), user, "outbox.edit", f"outbox:{entry_id}", f"{len(entry.mail.body)} karakter", f"{len(text)} karakter")  # metin yazılmaz
        return _outbox_dict(outbox.get(entry_id))  # type: ignore[arg-type]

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

    # --- atama, kilit, devralma (10.1) ----------------------------------------

    def _claim_dict(key: str, user: str, client: str) -> dict[str, object]:
        v = claims.view(key, user, client[:64], clock())
        conv = convs.get(key)
        return {"assignee": v.assignee,
                "lock": {"holder": v.lock_holder, "mine": v.lock_mine, "until": v.lock_until} if v.lock_holder else None,
                "owner": conv.owner.value if conv else None, "owner_reason": conv.owner_reason if conv else "",
                "users": auth.usernames()}

    @app.get("/api/claims/{key:path}")
    def get_claim(key: str, user: str = Depends(current_user), x_client_id: str = Header(default="")) -> dict:
        return _claim_dict(key, user, x_client_id)

    @app.post("/api/lock/{key:path}")
    def acquire_lock(key: str, user: str = Depends(csrf_guard), x_client_id: str = Header(default="")) -> dict:
        """Kilidi alır veya yeniler (sayfa açıkken düzenli çağrılır)."""
        if not x_client_id:
            raise HTTPException(422, "X-Client-Id başlığı gerekli")
        try:
            claims.acquire(key, user, x_client_id[:64], clock())
        except Locked as exc:
            raise HTTPException(423, f"Bu kaydı şu an {exc.holder} düzenliyor", headers={"X-Lock-Holder": exc.holder})
        return _claim_dict(key, user, x_client_id)

    @app.delete("/api/lock/{key:path}")
    def release_lock(key: str, user: str = Depends(csrf_guard), x_client_id: str = Header(default="")) -> dict:
        claims.release(key, user, x_client_id[:64])
        return _claim_dict(key, user, x_client_id)

    @app.put("/api/assignee/{key:path}")
    def set_assignee(key: str, body: AssigneeBody, user: str = Depends(csrf_guard),
                     x_client_id: str = Header(default="")) -> dict:
        if requests_store.get(key) is None and convs.get(key) is None:
            raise HTTPException(404, "kayıt bulunamadı")
        _lock_rule(key, user, x_client_id)
        assignee = body.assignee.strip()
        if assignee and assignee not in auth.usernames():
            raise HTTPException(422, "bu kullanıcı yok")
        before = claims.view(key, user, x_client_id[:64], clock()).assignee
        claims.assign(key, assignee)
        audit.add(clock(), user, "claim.assign", key, before, assignee)
        return _claim_dict(key, user, x_client_id)

    @app.post("/api/takeover/{key:path}")
    def takeover(key: str, body: TakeOverBody, user: str = Depends(csrf_guard),
                 x_client_id: str = Header(default="")) -> dict:
        """Görüşmeyi ekip devralır: asistan o zincire cevap vermez, mailler yalnız panele düşer."""
        _lock_rule(key, user, x_client_id)
        if convs.update(key, lambda c: take_over(c, f"{user}: {body.reason.strip() or 'ekip devraldı'}"), clock()) is None:
            raise HTTPException(404, "görüşme bulunamadı")
        audit.add(clock(), user, "conversation.takeover", key, "", "insan")
        return _claim_dict(key, user, x_client_id)

    @app.post("/api/giveback/{key:path}")
    def giveback(key: str, user: str = Depends(csrf_guard), x_client_id: str = Header(default="")) -> dict:
        """Görüşmeyi asistana geri verir; sayaçlar sıfırlanır."""
        _lock_rule(key, user, x_client_id)
        if convs.update(key, give_back, clock()) is None:
            raise HTTPException(404, "görüşme bulunamadı")
        audit.add(clock(), user, "conversation.giveback", key, "insan", "asistan")
        return _claim_dict(key, user, x_client_id)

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
        out = []
        for e in rows[-MAX_LIST:]:
            d = _outbox_dict(e)
            mail_in = queue.incoming(e.mail.headers.get("In-Reply-To", "")) if e.mail.headers.get("In-Reply-To") else None
            d["incoming"] = ({"sender": mail_in.sender, "name": mail_in.sender_name, "subject": mail_in.subject,
                              "text": mail_in.text[:INCOMING_PREVIEW_CHARS], "attachments": [x.filename for x in mail_in.attachments]}
                             if mail_in else None)
            out.append(d)
        return out

    @app.get("/api/queue")
    def queue_counts(_: str = Depends(current_user)) -> dict[str, int]:
        return queue.counts()

    # --- istatistik ve maliyet -----------------------------------------------

    usage, outcomes, prices = SqliteUsageLog(conn), OutcomeLog(conn), PriceTable(conn)

    def _since(days: int) -> datetime:
        if not 1 <= days <= 365:
            raise HTTPException(422, "gün sayısı 1-365 olmalı")
        return clock() - timedelta(days=days)

    def _totals_dict(t) -> dict[str, object]:
        return {"calls": t.calls, "input_tokens": t.input_tokens, "output_tokens": t.output_tokens,
                "cost": format(t.cost, "f"), "unpriced_calls": t.unpriced_calls}

    @app.get("/api/stats")
    def stats(days: int = 30, _: str = Depends(current_user)) -> dict:
        since = _since(days)
        return {"days": days, **outcomes.summary(since)}

    @app.get("/api/measure")
    def measure_report(days: int = 30, _: str = Depends(current_user)) -> dict:
        """Ölçüm: kategori, konu, devir nedeni ve giden cevapların akıbeti sayımları (başarı iddiası yok)."""
        return {"days": days, **measure.report(conn, _since(days), clock())}

    @app.get("/api/measure/weekly")
    def measure_weekly(_: str = Depends(current_user)) -> dict:
        """Biten son tam haftanın özeti (önceki haftayla karşılaştırmalı)."""
        w = measure.weekly(conn, clock())
        cur, prev = w["current"], w["previous"]
        return {"start": w["start"], "end": w["end"], "text": w["text"], "mails": cur["mails"],
                "current": {k: cur[k] for k in ("mails", "needs_reply", "totals", "fate", "topics")},
                "previous": {k: prev[k] for k in ("mails", "needs_reply", "totals")},
                "enabled": settings.get(measure.WEEKLY_SETTING, "") == "1", "last": settings.get("weekly_summary_note", "")}

    @app.get("/api/measure/weekly.pdf")
    def measure_weekly_pdf(_: str = Depends(current_user)) -> Response:
        """Geçen haftanın özeti PDF dosyası olarak (yalnız sayımlar)."""
        from ..weekly_pdf import build

        w = measure.weekly(conn, clock())
        return Response(build(w), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="haftalik-ozet-{w["start"]}.pdf"', "Cache-Control": "no-store"})

    @app.put("/api/settings/weekly-summary")
    def set_weekly_summary(body: WeeklyBody, user: str = Depends(admin_guard)) -> dict:
        if body.enabled and not settings.webhook_host():
            raise HTTPException(409, "önce Bildirimler ayarından bir webhook adresi girin")
        before = settings.get(measure.WEEKLY_SETTING, "") or "0"
        settings.put(measure.WEEKLY_SETTING, "1" if body.enabled else "0")
        audit.add(clock(), user, "settings.weekly_summary", "", before, "1" if body.enabled else "0")
        return {"enabled": body.enabled}

    @app.get("/api/usage")
    def usage_report(days: int = 30, _: str = Depends(admin_read)) -> dict:
        since = _since(days)
        total = usage.totals(since=since)
        mails = outcomes.summary(since)["total"]
        table = prices.all()
        currencies = {table[m][1] for m in usage.breakdown(since, "model") if m in table}
        return {
            "days": days, "total": _totals_dict(total), "mails": mails,
            "cost_per_mail": format((total.cost / mails).quantize(Decimal("0.0001")), "f") if mails and total.cost else None,
            "currency": currencies.pop() if len(currencies) == 1 else (None if not currencies else "karışık"),
            "by_layer": {k: _totals_dict(v) for k, v in usage.breakdown(since, "layer").items()},
            "by_model": {k: _totals_dict(v) for k, v in usage.breakdown(since, "model").items()},
            "by_day": {k: _totals_dict(v) for k, v in usage.breakdown(since, "day").items()},
        }

    @app.get("/api/pricing")
    def list_pricing(_: str = Depends(admin_read)) -> list[dict]:
        return [{"model": m, "input_per_mtok": format(p.input_per_mtok, "f"), "output_per_mtok": format(p.output_per_mtok, "f"),
                 "cached_per_mtok": None if p.cached_input_per_mtok is None else format(p.cached_input_per_mtok, "f"),
                 "currency": cur} for m, (p, cur) in prices.manual().items()]

    @app.put("/api/pricing/{model:path}")
    def set_pricing(model: str, body: PriceBody, user: str = Depends(admin_guard)) -> dict:
        try:
            prices.set(model, body.input_per_mtok, body.output_per_mtok, body.cached_per_mtok, body.currency)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), user, "pricing.set", model, "", f"{body.input_per_mtok}/{body.output_per_mtok} {body.currency.upper()}")
        return {"model": model}

    @app.delete("/api/pricing/{model:path}")
    def delete_pricing(model: str, user: str = Depends(admin_guard)) -> dict:
        if not prices.remove(model):
            raise HTTPException(404, "bu model için fiyat yok")
        audit.add(clock(), user, "pricing.remove", model)
        return {"model": model}

    # --- katalog eşitleme (14.1) -------------------------------------------------

    def _sync_service() -> SyncService:
        if catalog is None:
            raise HTTPException(404, "katalog yönetimi bu sunucuda kapalı")
        columns = list(catalog.profile.catalog_columns())
        fetcher = SourceFetcher(columns, http_get=sync_http_get or _default_get, resolve=sync_resolve or _resolve)
        return SyncService(settings, catalog, fetcher)

    @app.put("/api/settings/catalog-sync")
    def set_catalog_sync(body: CatalogSyncBody, user: str = Depends(admin_guard)) -> dict:
        try:
            config = validate_config(body.model_dump(exclude={"auth_header"}), sync_resolve or _resolve)
            _secrets_guard(lambda: settings.set_catalog_sync(config, body.auth_header or None))
        except (ValueError, SyncError) as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), user, "catalog.sync_config", body.kind, "", "kaydedildi")  # adres ve Authorization yazılmaz
        return _settings_view()

    @app.delete("/api/settings/catalog-sync")
    def delete_catalog_sync(user: str = Depends(admin_guard)) -> dict:
        if not settings.delete_catalog_sync():
            raise HTTPException(404, "kayıtlı katalog kaynağı yok")
        audit.add(clock(), user, "catalog.sync_config", "", "kaydedildi", "silindi")
        return _settings_view()

    @app.post("/api/settings/catalog-sync/token")
    def rotate_catalog_token(user: str = Depends(admin_guard)) -> dict:
        """Webhook jetonunu üretir/yeniler. Jeton yalnız bu cevapta görünür; veritabanında yalnız özeti durur."""
        token = new_token()
        settings.put("catalog_webhook_digest", token_digest(token))
        audit.add(clock(), user, "catalog.sync_token", "", "", "yenilendi")
        return {"token": token}

    @app.post("/api/catalog/sync/run")
    def run_catalog_sync(user: str = Depends(admin_guard)) -> dict:
        result = _sync_service().run(clock(), actor=user)
        audit.add(clock(), user, "catalog.sync_run", "", "", result.status)
        return {"status": result.status, "note": result.note, "version_id": result.version_id}

    # --- müşteriye stok nasıl söylenir ------------------------------------------

    STOCK_MODE_LABELS = {
        "kesin": "Kesin sayı (\"stokumuzda 36 adet var\")",
        "bant": "Var / sınırlı / yok (stok sayısı söylenmez)",
        "soyleme": "Söyleme (yalnız \"kataloğumuzda yer alıyor\"; stokta görünmüyorsa görüşme size düşer)",
    }

    def _stock_display_view() -> dict:
        mode, low = settings.stock_display()
        return {"mode": mode, "low": low, "modes": [{"id": k, "label": v} for k, v in STOCK_MODE_LABELS.items()]}

    @app.get("/api/stock-display")
    def get_stock_display(_: str = Depends(admin_read)) -> dict:
        return _stock_display_view()

    @app.put("/api/stock-display")
    def set_stock_display(body: StockDisplayBody, user: str = Depends(admin_guard)) -> dict:
        before = "/".join(map(str, settings.stock_display()))
        _secrets_guard(lambda: settings.set_stock_display(body.mode, body.low))
        audit.add(clock(), user, "settings.stock_display", "", before, f"{body.mode}/{body.low:g}")
        return _stock_display_view()

    # --- harici program bağlantısı (bağlayıcı) -----------------------------------

    connectors_dir = Path((environ if environ is not None else os.environ).get("POSTA_BAGLAYICILAR") or Path(__file__).resolve().parents[3] / "connectors")
    program_templates_dir = Path((environ if environ is not None else os.environ).get("POSTA_PROGRAM_SABLONLARI")
                                 or Path(__file__).resolve().parents[3] / "program_sablonlari")

    def _connector_service() -> ConnectorService:
        if catalog is None:
            raise HTTPException(404, "katalog yönetimi bu sunucuda kapalı")
        return ConnectorService(settings, CatalogSync(catalog), StockStore(conn), connectors_dir, list(catalog.profile.catalog_columns()))

    def _connector_view(service: ConnectorService) -> dict:
        config = service.config()
        return {
            "available": list_connectors(connectors_dir),
            "config": config.dump() if config else None,
            "password_set": settings.connector_secret_set(),
            "state": service.state(),
            "columns": list(catalog.profile.catalog_columns()) if catalog else [],
            "secrets_ready": settings.secrets_ready,
        }

    def _connector_options(body: ConnectorBody) -> tuple[ConnectorConfig, dict[str, str]]:
        """Gövdeyi doğrular; bağlayıcıya verilecek seçenekler (ayar + parola) ile ayara yazılacak yapılandırmayı döndürür."""
        try:
            config = ConnectorConfig.parse({"name": body.name, "options": body.options, "products_every": body.products_every,
                                            "stock_every": body.stock_every, "stock_max_age": body.stock_max_age, "auto_apply": body.auto_apply})
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        options = dict(config.options)
        password = body.password or (_secrets_guard(settings.connector_secret) if settings.connector_secret_set() else None)
        if password:
            options[PASSWORD_OPTION] = password
        return config, options

    @app.get("/api/connector")
    def get_connector(_: str = Depends(admin_read)) -> dict:
        return _connector_view(_connector_service())

    @app.post("/api/connector/schema")
    def connector_schema(body: ConnectorBody, user: str = Depends(admin_guard)) -> dict:
        """Sihirbaz: okunabilir tabloları ve sütunları listeler, ürün/stok eşlemesi önerir. Sorgu gerekmez; hiçbir şey kaydedilmez."""
        service = _connector_service()
        config, options = _connector_options(body)
        try:
            connector = load_connector(connectors_dir, config.name, options)
            tables = read_schema(connector)
        except ConnectorError as exc:
            audit.add(clock(), user, "connector.schema", config.name, "", "başarısız")
            return {"ok": False, "message": str(exc)}
        audit.add(clock(), user, "connector.schema", config.name, "", f"{len(tables)} tablo")
        dialect = getattr(connector, "dialect", "")
        return {"ok": True, "dialect": dialect, "tables": tables, "columns": service.columns,
                "suggest": {"products": guess_products(service.columns, tables), "stock": guess_stock(tables)},
                "templates": [t.public() for t in list_program_templates(program_templates_dir, dialect)]}

    @app.post("/api/connector/template")
    def connector_template(body: ConnectorTemplateBody, user: str = Depends(admin_guard)) -> dict:
        """Sihirbaz: hazır program şablonunu gerçek şemaya uygular ve eşleme önerisi döndürür. Kaydetmez; sorgu üretmez."""
        service = _connector_service()
        config, options = _connector_options(body)
        try:
            template = get_program_template(program_templates_dir, body.template)
        except TemplateError as exc:
            raise HTTPException(404, str(exc))
        try:
            connector = load_connector(connectors_dir, config.name, options)
            tables = read_schema(connector)
        except ConnectorError as exc:
            return {"ok": False, "message": str(exc)}
        dialect = getattr(connector, "dialect", "")
        if dialect != template.dialect:
            return {"ok": False, "message": f"bu şablon {template.dialect} veritabanı içindir; bağlantı {dialect or 'başka bir tür'}"}
        result = apply_template(template, tables, service.columns)
        audit.add(clock(), user, "connector.template", config.name, "", f"{template.id}: {len(result['missing'])} eksik")
        return {"ok": True, "template": template.public(), **result}

    @app.post("/api/connector/build")
    def connector_build(body: ConnectorBuildBody, user: str = Depends(admin_guard)) -> dict:
        """Sihirbaz: eşlemeyi gerçek şemaya karşı doğrulayıp SELECT sorgularına çevirir. Kaydetmez; sorgular ekranda gösterilir."""
        service = _connector_service()
        config, options = _connector_options(body)
        try:
            connector = load_connector(connectors_dir, config.name, options)
            tables = read_schema(connector)
        except ConnectorError as exc:
            return {"ok": False, "message": str(exc)}
        dialect = getattr(connector, "dialect", "")
        if not dialect:
            return {"ok": False, "message": "bu bağlayıcı sorgu üretimini desteklemiyor"}
        out: dict[str, object] = {"ok": True, "urun_sorgusu": "", "stok_sorgusu": ""}
        try:
            if body.products:
                out["urun_sorgusu"] = build_products(dialect, service.columns, tables, body.products)
            if body.stock:
                out["stok_sorgusu"] = build_stock(dialect, tables, body.stock)
        except MappingError as exc:
            raise HTTPException(422, str(exc))
        if not (out["urun_sorgusu"] or out["stok_sorgusu"]):
            raise HTTPException(422, "ürün veya stok eşlemesi verilmeli")
        audit.add(clock(), user, "connector.build", config.name, "", "sorgu üretildi")
        return out

    @app.post("/api/connector/test")
    def test_connector(body: ConnectorBody, user: str = Depends(admin_guard)) -> dict:
        """Bağlantıyı dener ve ilk satırları gösterir; hiçbir şey kaydetmez, katalog ve stok değişmez."""
        service = _connector_service()
        config, options = _connector_options(body)
        try:
            connector = load_connector(connectors_dir, config.name, options)
            ensure_data(connector)
            result = connector_preview(connector, service.columns)
        except ConnectorError as exc:
            audit.add(clock(), user, "connector.test", config.name, "", "başarısız")
            return {"ok": False, "message": str(exc)}
        audit.add(clock(), user, "connector.test", config.name, "", "başarılı")
        return {"ok": True, **result}

    @app.put("/api/connector")
    def set_connector(body: ConnectorBody, user: str = Depends(admin_guard)) -> dict:
        service = _connector_service()
        config, options = _connector_options(body)
        try:
            ensure_data(load_connector(connectors_dir, config.name, options))  # seçenekler bağlayıcıya uyuyor mu, sorgu var mı
        except ConnectorError as exc:
            raise HTTPException(422, str(exc))
        if body.password:
            _secrets_guard(lambda: settings.set_connector_secret(body.password))
        before = service.config()
        service.set_config(config)
        settings.put("connector_products_last_run", "")  # çalıştırıcı bir sonraki turda hemen çeksin
        settings.put("connector_stock_last_run", "")
        audit.add(clock(), user, "connector.set", config.name, before.name if before else "", config.name)  # seçenek değerleri yazılmaz
        return _connector_view(service)

    @app.delete("/api/connector")
    def delete_connector(user: str = Depends(admin_guard)) -> dict:
        service = _connector_service()
        before = service.config()
        if before is None:
            raise HTTPException(404, "kayıtlı bağlantı yok")
        service.set_config(None)
        settings.delete_connector_secret()
        audit.add(clock(), user, "connector.set", before.name, before.name, "silindi")
        return _connector_view(service)

    @app.post("/api/connector/run")
    def run_connector(body: ConnectorRunBody, user: str = Depends(admin_guard)) -> dict:
        """Kayıtlı bağlantıdan şimdi çeker. Ürünler yine katalog kapısından geçer (inceleme/onay)."""
        service = _connector_service()
        config = service.config()
        if config is None:
            raise HTTPException(409, "bağlantı ayarlanmamış")
        if body.part == "stock":
            status, note = service.run_stock(clock())
        else:
            result = service.run_products(clock(), actor=user)
            status, note = result.status, result.note
        audit.add(clock(), user, "connector.run", f"{config.name}:{body.part}", "", status)
        return {"status": status, "note": note}

    @app.post("/api/catalog/webhook", include_in_schema=False)
    async def catalog_webhook(request: Request, authorization: str = Header(default="")) -> dict:
        """Dış sistem katalog gönderir (CSV veya JSON). Oturum yok; `Authorization: Bearer <jeton>` ile doğrulanır."""
        digest = settings.get("catalog_webhook_digest", "")
        token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
        if not digest or not token or not secrets.compare_digest(token_digest(token), digest):
            raise HTTPException(401, "jeton geçersiz")
        body = await request.body()
        if len(body) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "gövde çok büyük")
        service = _sync_service()
        try:
            data = parse_webhook_body(list(catalog.profile.catalog_columns()), body, request.headers.get("content-type", ""))
        except SyncError as exc:
            raise HTTPException(422, str(exc))
        result = service.ingest_push(data, clock())
        audit.add(clock(), "webhook", "catalog.webhook", "", "", result.status)
        return {"status": result.status, "note": result.note}

    # --- gizlilik: saklama süresi ve silme (13.1) -------------------------------

    retention = Retention(conn)

    def _retention_days() -> int:
        raw = settings.get("retention_days", "")
        return int(raw) if raw.isdigit() else DEFAULT_DAYS

    @app.get("/api/privacy")
    def privacy(_: str = Depends(admin_read)) -> dict:
        return {"retention_days": _retention_days(), "memory_days": _memory_days(), "last_purge": settings.get("last_purge", ""),
                "tombstones": len(retention.export_tombstones())}

    def _memory_days() -> int:
        raw = settings.get("memory_days", "")
        return int(raw) if raw.isdigit() else DEFAULT_MEMORY_DAYS

    @app.put("/api/privacy/memory-days")
    def set_memory_days(body: RetentionBody, user: str = Depends(admin_guard)) -> dict:
        old = _memory_days()
        settings.put("memory_days", str(validate_memory_days(body.days)))
        audit.add(clock(), user, "privacy.memory_days", "", str(old), str(body.days))
        return {"memory_days": body.days}

    memory = CustomerMemory(conn)

    def _memory_view(m) -> dict:
        reqs = []
        for key in reversed(m.requests):
            row = conn.execute("SELECT status, created_at FROM requests WHERE key=?", (key,)).fetchone()
            reqs.append({"key": key, "status": row["status"] if row else "", "created_at": row["created_at"] if row else 0, "exists": row is not None})
        return {"address": m.address, "first_at": m.first_at, "last_at": m.last_at, "mails": m.mails,
                "topics": dict(sorted(m.topics.items(), key=lambda kv: -kv[1])),
                "products": [{"code": k, "count": v} for k, v in sorted(m.products.items(), key=lambda kv: (-kv[1], kv[0]))],
                "requests": reqs}

    @app.get("/api/customers")
    def customers(q: str = "", _: str = Depends(current_user)) -> dict:
        """Müşteri hafızası: gönderici başına kısa kayıt (mail içeriği değil). Son yazışa göre."""
        items = memory.list(q)
        return {"memory_days": _memory_days(),
                "items": [{"address": m.address, "last_at": m.last_at, "mails": m.mails, "requests": len(m.requests)} for m in items]}

    @app.get("/api/customers/detail")
    def customer_detail(address: str, _: str = Depends(current_user)) -> dict:
        m = memory.get(address)
        if m is None:
            raise HTTPException(404, "bu adres için hafıza kaydı yok")
        return _memory_view(m)

    @app.put("/api/privacy/retention")
    def set_retention(body: RetentionBody, user: str = Depends(admin_guard)) -> dict:
        old = _retention_days()
        settings.put("retention_days", str(validate_days(body.days)))
        audit.add(clock(), user, "privacy.retention", "", str(old), str(body.days))
        return {"retention_days": body.days}

    @app.post("/api/privacy/purge")
    def purge_now(user: str = Depends(admin_guard)) -> dict:
        counts = retention.purge_expired(clock(), _retention_days(), _memory_days())
        settings.put("last_purge", clock().isoformat(timespec="minutes"))
        audit.add(clock(), user, "privacy.purge", "", "", str(counts.total()))
        return counts.as_dict()

    @app.post("/api/privacy/forget")
    def forget(body: ForgetBody, user: str = Depends(admin_guard)) -> dict:
        """Bir adrese ait tüm kayıtları siler. Denetim kaydına adres yazılmaz (yalnız silinen kayıt sayısı)."""
        try:
            counts = retention.forget_sender(body.email, clock())
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), user, "privacy.forget", "", "", str(counts.total()))
        return counts.as_dict()

    # --- sağlık ---------------------------------------------------------------

    worker_status = WorkerStatus(conn)

    @app.get("/saglik")
    def public_health(response: Response) -> dict[str, str]:
        """İzleme araçları için: kimlik gerektirmez, ayrıntı vermez. Asistan durduysa 503."""
        h = worker_status.read(clock())
        if h.state in {"durdu"}:
            response.status_code = 503
        return {"api": "ok", "asistan": h.state}

    @app.get("/api/health")
    def health(_: str = Depends(current_user)) -> dict:
        h = worker_status.read(clock())
        queue_counts = queue.counts()
        failed_sends = len(outbox.list(OutboxStatus.FAILED))
        missing = []
        if not settings.mailbox_password_set() or settings.mailbox_values() is None:
            missing.append("mail kutusu")
        if not any(k.is_set for k in settings.key_status()):
            missing.append("model API anahtarı")
        if not settings.get("company_name", ""):
            missing.append("firma adı")
        return {"state": h.state, "note": h.note, "started_at": h.started_at, "heartbeat_at": h.heartbeat_at,
                "last_run_at": h.last_run_at, "last_mail_at": h.last_mail_at, "fetch_error": h.fetch_error,
                "runs": h.runs, "processed": h.processed, "queue": queue_counts, "failed_sends": failed_sends,
                "missing_settings": missing}

    # --- ayarlar ---------------------------------------------------------------

    settings = SettingsStore(conn, master_key)
    env = environ if environ is not None else os.environ

    def _settings_view() -> dict[str, object]:
        provider, model = settings.provider()
        keys = {k.provider: k for k in settings.key_status()}
        auto = AutoSendSettings.from_env(env)
        return {
            "provider": provider, "model": model, "effort": settings.effort(), "base_url": settings.base_url(),
            "layers": settings.layers(), "catalog": catalog_for_panel(), "catalog_updated": CATALOG_UPDATED,
            "providers": [{"id": p.id, "label": p.label, "default_model": p.default_model, "hint": p.hint,
                           "custom_url": p.custom_url, "effort_supported": p.effort,
                           "key_set": keys[p.id].is_set, "key_last4": keys[p.id].last4} for p in available_providers()],
            "secrets": {"ready": settings.secrets_ready, "problem": settings.problem},
            "company_name": settings.get("company_name", ""),
            "catalog_sync": {"config": settings.catalog_sync_config(), "auth_set": settings.catalog_auth_set(),
                             "webhook_token_set": bool(settings.get("catalog_webhook_digest", "")),
                             "state": json.loads(settings.get("catalog_sync_state", "") or "null"), "kinds": list(KINDS)},
            "oauth": {"providers": [{"id": p.id, "label": p.label} for p in PROVIDERS.values()],
                      "values": settings.oauth_values(), "connected": settings.oauth_connected(),
                      "client_secret_set": settings.oauth_secret_set()},
            "mailbox": {"values": settings.mailbox_values(), "password_set": settings.mailbox_password_set(),
                        "last": settings.get("mailbox_last", "")},
            "webhook": {"set": bool(settings.webhook_host()), "host": settings.webhook_host(),
                        "last": settings.get("webhook_last", "")},
            "auto_send": {"enabled": auto.enabled, "delay_seconds": auto.delay_seconds,
                          "intents": sorted(i.value for i in auto.intents),
                          "note": "Bu sunucunun ortamına göre; kapatmak için POSTA_OTOMATIK_GONDERIM=0"},
        }

    def _secrets_guard(fn):
        try:
            return fn()
        except SecretsUnavailable as exc:
            raise HTTPException(503, str(exc))
        except ValueError as exc:
            raise HTTPException(422, str(exc))

    def _info_view() -> dict:
        topics = company_info.load(settings.get(company_info.SETTING_KEY))
        hints = company_info.hints()
        return {"topics": [{"id": t.id, "question": t.question, "answer": t.answer, "custom": t.custom,
                            "hint": hints.get(t.id, "")} for t in topics],
                "max_answer": company_info.MAX_ANSWER, "max_question": company_info.MAX_QUESTION}

    @app.get("/api/company-info")
    def get_company_info(_: str = Depends(current_user)) -> dict:
        return _info_view()

    @app.get("/api/company-info/suggestions")
    def company_info_suggestions(days: int = 30, _: str = Depends(current_user)) -> dict:
        """Size kalan genel sorulardan, cevabı yazılırsa asistanın kendisi cevaplayacağı konular (kural tabanlı, modelsiz)."""
        topics = company_info.load(settings.get(company_info.SETTING_KEY))
        return {"days": days, **learning.suggestions(conn, _since(days), topics)}

    @app.put("/api/company-info")
    def put_company_info(body: CompanyInfoBody, user: str = Depends(admin_guard)) -> dict:
        try:
            topics = company_info.validate([t.model_dump() for t in body.topics])
        except company_info.InfoError as exc:
            raise HTTPException(422, str(exc))
        before = len(company_info.answerable(company_info.load(settings.get(company_info.SETTING_KEY))))
        settings.put(company_info.SETTING_KEY, company_info.dump(topics))
        audit.add(clock(), user, "company_info.save", "", f"{before} cevap", f"{len(company_info.answerable(topics))} cevap")
        return _info_view()

    @app.get("/api/settings")
    def get_settings(_: str = Depends(current_user)) -> dict:
        return _settings_view()

    @app.put("/api/settings/provider")
    def set_provider(body: ProviderBody, user: str = Depends(admin_guard)) -> dict:
        old = "/".join(settings.provider())
        try:
            _secrets_guard(lambda: settings.set_provider(body.provider, body.model, base_url=body.base_url, effort=body.effort))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        audit.add(clock(), user, "settings.provider", "provider", old, f"{body.provider}/{body.model}")
        return _settings_view()

    @app.get("/api/settings/models/live")
    def live_model_list(_: str = Depends(admin_read)) -> dict:
        """Seçili servisin kendi model listesi (kayıtlı anahtarla). Yalnız kimlik ve ad döner."""
        config = _secrets_guard(settings.provider_config)
        if config is None:
            raise HTTPException(409, "önce API anahtarını (ve özel serviste adresi) girin")
        try:
            models = live_models(config, provider_transport)
        except ProviderError as exc:
            raise HTTPException(502, str(exc).replace(config.api_key, "***")[:200]) from None
        return {"models": models}

    @app.put("/api/settings/layers")
    def set_layers(body: LayersBody, user: str = Depends(admin_guard)) -> dict:
        """Katman başına (maili anlama, cevap cilası) ayrı model ve efor; boş bırakılan varsayılanı kullanır."""
        old = json.dumps(settings.layers(), ensure_ascii=False)
        try:
            _secrets_guard(lambda: settings.set_layers({k: v.model_dump() for k, v in body.layers.items()}))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        audit.add(clock(), user, "settings.layers", "layers", old[:200], json.dumps(settings.layers(), ensure_ascii=False)[:200])
        return {"layers": settings.layers()}

    @app.put("/api/settings/key/{provider}")
    def set_key(provider: str, body: ApiKeyBody, user: str = Depends(admin_guard)) -> dict:
        _secrets_guard(lambda: settings.set_api_key(provider, body.api_key))
        audit.add(clock(), user, "settings.key", provider, "", "girildi")  # anahtarın kendisi/özeti yazılmaz
        return _settings_view()

    @app.delete("/api/settings/key/{provider}")
    def delete_key(provider: str, user: str = Depends(admin_guard)) -> dict:
        if not settings.delete_api_key(provider):
            raise HTTPException(404, "bu sağlayıcı için kayıtlı anahtar yok")
        audit.add(clock(), user, "settings.key", provider, "girildi", "silindi")
        return _settings_view()

    notifier = Notifier(conn)

    @app.put("/api/settings/mailbox")
    def set_mailbox(body: MailboxBody, user: str = Depends(admin_guard)) -> dict:
        values = body.model_dump(exclude={"password", "company_name"})
        _secrets_guard(lambda: settings.set_mailbox(values, body.password))
        if body.company_name.strip():
            settings.put("company_name", body.company_name.strip())
        audit.add(clock(), user, "settings.mailbox", body.imap_host, "", "kaydedildi")  # parola yazılmaz
        return _settings_view()

    oauth_states = OAuthStates(conn)

    @app.put("/api/settings/oauth")
    def set_oauth(body: OAuthBody, user: str = Depends(admin_guard)) -> dict:
        _secrets_guard(lambda: settings.set_oauth(provider=body.provider, client_id=body.client_id, client_secret=body.client_secret or None,
                                                  tenant=body.tenant, public_url=body.public_url, username=body.username))
        if body.company_name.strip():
            settings.put("company_name", body.company_name.strip())
        audit.add(clock(), user, "settings.oauth", body.provider, "", "ayarlandı")  # sır ve jeton yazılmaz
        return _settings_view()

    @app.post("/api/oauth/start")
    def oauth_start(user: str = Depends(admin_guard)) -> dict:
        """İzin sayfasının adresini döner; panel tarayıcıyı oraya yönlendirir. Dönüşte `/api/oauth/callback` çalışır."""
        oauth = settings.oauth_values()
        if not oauth or not settings.oauth_secret_set():
            raise HTTPException(409, "önce OAuth ayarlarını kaydedin")
        provider = PROVIDERS[oauth["provider"]]
        verifier, challenge = pkce_pair()
        state = oauth_states.create(user, provider.id, verifier, clock())
        mailbox = settings.mailbox_values() or {}
        url = authorization_url(provider, client_id=oauth["client_id"], redirect_uri=oauth["public_url"] + "/api/oauth/callback",
                                state=state, challenge=challenge, tenant=oauth.get("tenant", "organizations"),
                                login_hint=str(mailbox.get("username", "")))
        return {"url": url}

    @app.get("/api/oauth/callback", include_in_schema=False)
    def oauth_callback(state: str = "", code: str = "", error: str = "") -> HTMLResponse:
        """Sağlayıcıdan dönüş. Çerez gelmez (SameSite=Strict); kimlik `state` ile doğrulanır, tek kullanımlıktır."""
        oauth = settings.oauth_values()
        base = (oauth or {}).get("public_url", "")

        def back(result: str) -> HTMLResponse:
            # Doğrudan yönlendirme yerine ara sayfa: sağlayıcıdan gelen zincirde SameSite=Strict çerez gitmez, bu sayfadan
            # yapılan yönlendirme kendi sitemizden başladığı için oturum çerezi gider ve kullanıcı giriş ekranına düşmez.
            target = f"{base}/ayarlar?oauth={result}"
            return HTMLResponse(f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={target}">'
                                f'<title>Yönlendiriliyor</title><a href="{target}">Devam</a>',
                                headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})

        pending = oauth_states.consume(state, clock()) if state else None
        if pending is None or not oauth or not base:
            raise HTTPException(400, "geçersiz veya süresi dolmuş bağlantı isteği")
        if error or not code:
            audit.add(clock(), pending.user, "settings.oauth_connect", pending.provider, "", "reddedildi")
            return back("red")
        client = settings.oauth_client(oauth_transport)
        try:
            tokens = client.exchange_code(code, pending.verifier, base + "/api/oauth/callback") if client else None
        except OAuthError:
            tokens = None
        if tokens is None or not tokens.refresh_token:
            audit.add(clock(), pending.user, "settings.oauth_connect", pending.provider, "", "başarısız")
            return back("hata")
        settings.set_oauth_refresh(tokens.refresh_token)
        audit.add(clock(), pending.user, "settings.oauth_connect", pending.provider, "", "bağlandı")
        return back("tamam")

    @app.delete("/api/settings/mailbox")
    def delete_mailbox(user: str = Depends(admin_guard)) -> dict:
        if not settings.delete_mailbox():
            raise HTTPException(404, "kayıtlı mail kutusu yok")
        audit.add(clock(), user, "settings.mailbox", "", "kaydedildi", "silindi")
        return _settings_view()

    @app.post("/api/settings/mailbox/test")
    def test_mailbox(user: str = Depends(admin_guard)) -> dict:
        """IMAP ve SMTP'de oturum açar; mail okumaz, göndermez."""
        config = _secrets_guard(lambda: settings.mailbox_config(oauth_transport=oauth_transport, clock=clock))
        if config is None:
            raise HTTPException(409, "mail kutusu bilgileri girilmemiş")
        kwargs = {"imap": mailbox_imap, "smtp": mailbox_smtp} if mailbox_imap and mailbox_smtp else {}
        ok, message = check_mailbox(config, **kwargs)
        settings.put("mailbox_last", f"{clock().isoformat(timespec='minutes')} · {'bağlantı çalışıyor' if ok else message}")
        audit.add(clock(), user, "settings.mailbox_test", config.imap_host, "", "başarılı" if ok else "başarısız")
        return {"ok": ok, "message": message}

    def _webhook_url() -> str:
        url = _secrets_guard(settings.webhook)
        if not url:
            raise HTTPException(409, "webhook adresi girilmemiş")
        return url

    @app.get("/api/notifications")
    def notifications(_: str = Depends(current_user)) -> dict:
        items = notifier.current(clock())
        return {"count": len(items),
                "items": [{"key": i.key, "kind": i.kind, "label": i.label, "ref": i.ref, "since": i.since} for i in items]}

    @app.put("/api/settings/webhook")
    def set_webhook(body: WebhookBody, user: str = Depends(admin_guard)) -> dict:
        try:
            url = validate_webhook_url(body.url)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        host = _secrets_guard(lambda: settings.set_webhook(url))
        notifier.baseline(clock())  # mevcut birikim değil, yalnız bundan sonrakiler bildirilir
        settings.put("webhook_last", "")
        audit.add(clock(), user, "settings.webhook", host, "", "girildi")  # adresin yol kısmı (jeton) yazılmaz
        return _settings_view()

    @app.delete("/api/settings/webhook")
    def delete_webhook(user: str = Depends(admin_guard)) -> dict:
        if not settings.delete_webhook():
            raise HTTPException(404, "kayıtlı webhook yok")
        audit.add(clock(), user, "settings.webhook", "", "girildi", "silindi")
        return _settings_view()

    @app.post("/api/settings/webhook/test")
    def test_webhook(user: str = Depends(admin_guard)) -> dict:
        ok, note = notifier.post(_webhook_url(), "Posta Asistan: webhook bağlantı denemesi.", provider_transport)
        audit.add(clock(), user, "settings.webhook_test", settings.webhook_host(), "", "başarılı" if ok else "başarısız")
        return {"ok": ok, "message": note}

    @app.post("/api/notifications/dispatch")
    def dispatch_notifications(user: str = Depends(admin_guard)) -> dict:
        """Bildirilmemiş maddeleri şimdi webhook'a yollar (düzenli çalıştırma `posta bildir` ile)."""
        sent, note = notifier.dispatch(_webhook_url(), clock(), provider_transport)
        settings.put("webhook_last", f"{clock().isoformat(timespec='minutes')} · {note}")
        return {"sent": sent, "message": note}

    @app.post("/api/settings/test")
    def test_connection(provider: str = "", user: str = Depends(admin_guard)) -> dict:
        """Seçili (ya da bir göreve atanmış ikinci) sağlayıcıya çok küçük bir istek atar. Müşteri verisi içermez ("Yalnızca OK yaz.")."""
        if provider and provider != settings.provider()[0]:
            if provider not in {p.id for p in available_providers()}:
                raise HTTPException(422, "bilinmeyen sağlayıcı")
            model = next((r["model"] for r in settings.layers().values() if r["provider"] == provider and r["model"]), "")
            config = _secrets_guard(lambda: settings.config_for(provider, model))
        else:
            config = _secrets_guard(settings.provider_config)
        if config is None:
            raise HTTPException(409, "bu sağlayıcı için API anahtarı girilmemiş")
        try:
            ok, message = check_connection(make_client(config, provider_transport))
        except ProviderError as exc:
            ok, message = False, str(exc)
        message = message.replace(config.api_key, "***")  # anahtar hata metnine sızmasın
        audit.add(clock(), user, "settings.test", f"{config.provider}/{config.model}", "", "başarılı" if ok else "başarısız")
        return {"ok": ok, "message": message[:300]}

    # --- katalog -------------------------------------------------------------

    def need_catalog() -> ManagedCatalog:
        if catalog is None:
            raise HTTPException(404, "bu sunucuda katalog yönetimi kapalı")
        return catalog

    def _item_dict(i) -> dict[str, object]:
        return {"code": i.code, "values": i.values, "stock": i.stock, "updated": i.updated.isoformat() if i.updated else None,
                "price": None if i.price is None else {
                    "amount": format(i.price.amount, "f"), "currency": i.price.currency,
                    "vat_status": i.price.vat_status, "vat_rate": None if i.price.vat_rate is None else format(i.price.vat_rate, "f")}}

    @app.get("/api/catalog")
    def catalog_state(_: str = Depends(current_user)) -> dict:
        cat = need_catalog()
        today = clock().date()
        return {
            "active_id": cat.active_id,
            "maintenance": cat.maintenance,
            "checked_on": cat.checked_on.isoformat() if cat.checked_on else None,
            "updated_at": cat.updated_at.isoformat() if cat.updated_at else None,
            "stale": cat.is_stale(today, cat.profile.max_catalog_age_days),
            "max_age_days": cat.profile.max_catalog_age_days,
            "has_stock": bool(cat.profile.stock_field), "has_price": bool(cat.profile.price_field),
            "low_stock_threshold": int(settings.get("low_stock_threshold", "") or 0),
            "profile_name": cat.profile.name, "columns": cat.columns(),
            "versions": [vars(v) for v in cat.versions()],
        }

    @app.get("/api/catalog/items")
    def catalog_items(q: str = "", _: str = Depends(current_user)) -> list[dict]:
        needle = q.strip().lower()
        rows = [i for i in need_catalog().items()
                if not needle or needle in i.code.lower() or any(needle in str(v).lower() for v in i.values.values() if v is not None)]
        return [_item_dict(i) for i in rows[:MAX_LIST]]

    @app.put("/api/catalog/upload")
    async def catalog_upload(request: Request, user: str = Depends(admin_guard)) -> dict:
        """Ham CSV baytları gövdede gelir. Doğrulanır ve rapor döner; onaylanana kadar etkinleşmez."""
        cat = need_catalog()
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, "dosya çok büyük")
        data = await request.body()
        try:
            report = cat.preview(data, user, clock())
        except CatalogUpdateError as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), user, "catalog.upload", f"sha:{report['fingerprint']}", "", f"{report['item_count']} kayıt")
        return report

    @app.post("/api/catalog/apply")
    def catalog_apply(body: ApplyBody, user: str = Depends(admin_guard)) -> dict:
        cat = need_catalog()
        before = cat.active_id
        try:
            vid = cat.apply_pending(body.fingerprint, user, clock(), body.accept_errors)
        except CatalogUpdateError as exc:
            raise HTTPException(409, str(exc))
        audit.add(clock(), user, "catalog.apply", f"catalog:{vid}", f"v{before}", f"v{vid}")
        return {"active_id": vid}

    @app.post("/api/catalog/rollback")
    def catalog_rollback(body: RollbackBody, user: str = Depends(admin_guard)) -> dict:
        cat = need_catalog()
        before = cat.active_id
        try:
            cat.rollback(body.version_id, user, clock())
        except CatalogUpdateError as exc:
            raise HTTPException(404, str(exc))
        audit.add(clock(), user, "catalog.rollback", f"catalog:{body.version_id}", f"v{before}", f"v{body.version_id}")
        return {"active_id": body.version_id}

    @app.put("/api/catalog/maintenance")
    def catalog_maintenance(body: MaintenanceBody, user: str = Depends(admin_guard)) -> dict:
        cat = need_catalog()
        before = cat.maintenance
        cat.set_maintenance(body.on)
        audit.add(clock(), user, "catalog.maintenance", "catalog", str(before).lower(), str(body.on).lower())
        return {"maintenance": body.on}

    @app.post("/api/catalog/checked")
    def catalog_checked(user: str = Depends(admin_guard)) -> dict:
        cat = need_catalog()
        cat.mark_checked(clock().date())
        audit.add(clock(), user, "catalog.checked", "catalog", "", clock().date().isoformat())
        return {"checked_on": clock().date().isoformat()}

    @app.post("/api/catalog/items")
    def catalog_add_item(body: ItemAddBody, user: str = Depends(admin_guard)) -> dict:
        """Elle yeni kayıt ekler (panelde "Ürün ekle"). Sonuç yeni bir katalog sürümüdür; geri alınabilir."""
        cat = need_catalog()
        if any(len(v) > 200 for v in body.values.values()):
            raise HTTPException(422, "değerler en fazla 200 karakter olabilir")
        try:
            item, warnings = cat.add_item(body.values, actor=user, now=clock(), today=clock().date())
        except CatalogUpdateError as exc:
            raise HTTPException(422, str(exc))
        audit.add(clock(), user, "catalog.item_add", item.code, "", "eklendi")
        return {"item": _item_dict(item), "warnings": warnings}

    @app.get("/api/catalog/template.csv")
    def catalog_template(_: str = Depends(current_user)) -> Response:
        """Profilin sütunlarını içeren boş CSV şablonu."""
        return Response(need_catalog().template_csv(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="katalog-sablon.csv"'})

    @app.put("/api/catalog/low-stock")
    def set_low_stock(body: LowStockBody, user: str = Depends(admin_guard)) -> dict:
        """Az stok eşiği (adet). 0: uyarı kapalı. Yalnız panelde işaretlemek içindir; asistanın cevabını değiştirmez."""
        settings.put("low_stock_threshold", str(body.threshold))
        audit.add(clock(), user, "catalog.low_stock", "", "", str(body.threshold))
        return {"threshold": body.threshold}

    @app.post("/api/catalog/items/bulk")
    def catalog_bulk_edit(body: BulkEditBody, user: str = Depends(admin_guard)) -> dict:
        """Seçili kayıtların stok/fiyatını tek sürümde değiştirir (hepsi ya da hiçbiri); tek tıkla geri alınabilir."""
        cat = need_catalog()
        note = body.note.strip() or f"toplu düzenleme ({len(body.changes)} kayıt)"
        try:
            pairs = cat.edit_items([(c.code, c.stock, c.price) for c in body.changes], actor=user, now=clock(),
                                   today=clock().date(), note=note)
        except CatalogUpdateError as exc:
            raise HTTPException(404 if "bulunamadı" in str(exc) else 422, str(exc))
        audit.add(clock(), user, "catalog.bulk_edit", f"{len(pairs)} kayıt", "", note)
        return {"updated": len(pairs), "items": [_item_dict(new) for _, new in pairs]}

    @app.put("/api/catalog/items/{code:path}")
    def catalog_edit_item(code: str, body: ItemEditBody, user: str = Depends(admin_guard)) -> dict:
        cat = need_catalog()
        if body.stock is None and body.price is None:
            raise HTTPException(422, "stok veya fiyat verilmeli")
        try:
            old, new = cat.edit_item(code, stock=body.stock, price=body.price, actor=user, now=clock(), today=clock().date())
        except CatalogUpdateError as exc:
            raise HTTPException(404 if "bulunamadı" in str(exc) else 422, str(exc))
        def fmt(i) -> str:
            return f"stok {i.stock:g}" if i.price is None else f"stok {i.stock:g}, fiyat {i.price.amount}"
        audit.add(clock(), user, "catalog.item", code, fmt(old), fmt(new))
        return _item_dict(new)

    return app
