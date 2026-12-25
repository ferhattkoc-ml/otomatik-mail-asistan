"""OAuth 2.0 ile Gmail ve Microsoft 365 bağlantısı (12.1, 12.2).

Akış: yetkilendirme kodu + PKCE. Yönetici panelden "Bağlan" der, sağlayıcının izin sayfasına gider, geri dönüşte (`/api/oauth/callback`)
yenileme jetonu şifreli saklanır. Sonrasında IMAP/SMTP oturumları XOAUTH2 ile, her bağlantıda taze erişim jetonuyla açılır.

Güvenlik:
- `state` rastgele, tek kullanımlık, 10 dakika geçerli ve sunucuda başlatan yöneticiye bağlıdır. Geri dönüş isteği çerez taşımaz
  (SameSite=Strict, sağlayıcıdan gelen yönlendirmede gönderilmez), kimlik doğrulaması `state` ile yapılır.
- PKCE doğrulayıcı sunucuda kalır, tarayıcıya yalnız sınama değeri gider.
- İstemci sırrı ve yenileme jetonu şifreli saklanır (settings_store), ekranda/loga/hata metnine girmez.
- Erişim jetonu yalnız bellekte tutulur ve süresi dolmadan yenilenir.

Not: Gmail için "https://mail.google.com/" kapsamı gerekir (Google'ın IMAP/SMTP için istediği tek kapsam; uygulama Google Cloud'da
"hassas kapsam" doğrulaması isteyebilir). Microsoft 365'te kutu için "SMTP AUTH" yöneticide açık olmalı.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from urllib.parse import urlencode, urlparse

from .db import epoch
from .providers import ProviderError, Transport, _urllib_transport

STATE_TTL = 600
EXPIRY_MARGIN = 60


class OAuthError(Exception):
    """Jeton alınamadı. `permanent`: yeniden bağlanmak gerekir (iptal edilmiş/geçersiz yetki)."""

    def __init__(self, message: str, *, permanent: bool = False) -> None:
        super().__init__(message)
        self.permanent = permanent


@dataclass(frozen=True)
class OAuthProvider:
    id: str
    label: str
    auth_url: str      # {tenant} yer tutucusu olabilir
    token_url: str
    scopes: tuple[str, ...]
    imap_host: str
    smtp_host: str
    smtp_port: int
    extra_auth: tuple[tuple[str, str], ...] = ()


PROVIDERS: dict[str, OAuthProvider] = {
    "google": OAuthProvider(
        "google", "Gmail / Google Workspace", "https://accounts.google.com/o/oauth2/v2/auth", "https://oauth2.googleapis.com/token",
        ("https://mail.google.com/",), "imap.gmail.com", "smtp.gmail.com", 465,
        (("access_type", "offline"), ("prompt", "consent"))),
    "microsoft": OAuthProvider(
        "microsoft", "Microsoft 365 / Outlook", "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize",
        "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
        ("https://outlook.office.com/IMAP.AccessAsUser.All", "https://outlook.office.com/SMTP.Send", "offline_access"),
        "outlook.office365.com", "smtp.office365.com", 587, (("prompt", "select_account"),)),
}
_TENANT = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,100}")


def validate_tenant(tenant: str) -> str:
    tenant = tenant.strip() or "organizations"
    if not _TENANT.fullmatch(tenant):
        raise ValueError("kiracı (tenant) kimliği geçersiz")
    return tenant


def validate_public_url(url: str) -> str:
    """Panelin dışarıdan açılan adresi. Sağlayıcı geri dönüşü buraya yapar: https, yalnız geliştirmede localhost için http."""
    url = url.strip().rstrip("/")
    parsed = urlparse(url)
    local = parsed.hostname in {"localhost", "127.0.0.1"}
    if not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("panel adresi yalnız adres olmalı (örn. https://panel.firma.com)")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise ValueError("panel adresi https:// ile başlamalı (yalnız localhost için http)")
    return url


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorization_url(provider: OAuthProvider, *, client_id: str, redirect_uri: str, state: str, challenge: str,
                      tenant: str = "organizations", login_hint: str = "") -> str:
    params = [("client_id", client_id), ("redirect_uri", redirect_uri), ("response_type", "code"), ("scope", " ".join(provider.scopes)),
              ("state", state), ("code_challenge", challenge), ("code_challenge_method", "S256"), *provider.extra_auth]
    if login_hint:
        params.append(("login_hint", login_hint))
    return provider.auth_url.format(tenant=validate_tenant(tenant)) + "?" + urlencode(params)


def xoauth2_string(user: str, token: str) -> bytes:
    return f"user={user}\x01auth=Bearer {token}\x01\x01".encode("utf-8")


# ---------------------------------------------------------------------------
# Jeton uç noktası
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str     # yenilemede sağlayıcı yenisini vermeyebilir; boşsa eskisi korunur
    expires_in: int


class OAuthClient:
    def __init__(self, provider: OAuthProvider, client_id: str, client_secret: str, tenant: str = "organizations",
                 transport: Transport | None = None) -> None:
        self.provider, self.client_id, self.client_secret = provider, client_id, client_secret
        self.token_url = provider.token_url.format(tenant=validate_tenant(tenant))
        self.transport = transport or _urllib_transport

    def _post(self, fields: dict[str, str]) -> TokenSet:
        body = urlencode({**fields, "client_id": self.client_id, "client_secret": self.client_secret}).encode("ascii")
        try:
            status, raw = self.transport(self.token_url, {"content-type": "application/x-www-form-urlencoded", "accept": "application/json"},
                                         body, 20.0)
        except ProviderError:
            raise OAuthError("sağlayıcıya ulaşılamadı") from None
        try:
            data = json.loads(raw)
        except ValueError:
            data = {}
        if status != 200 or "access_token" not in data:
            # sağlayıcının hata kodu ("invalid_grant" gibi) güvenli; açıklama metni alınmaz
            code = str(data.get("error", f"HTTP {status}"))[:40] if isinstance(data, dict) else f"HTTP {status}"
            raise OAuthError(f"jeton alınamadı ({code})", permanent=code in {"invalid_grant", "invalid_client", "unauthorized_client"})
        return TokenSet(str(data["access_token"]), str(data.get("refresh_token", "")), int(data.get("expires_in", 3600)))

    def exchange_code(self, code: str, verifier: str, redirect_uri: str) -> TokenSet:
        return self._post({"grant_type": "authorization_code", "code": code, "code_verifier": verifier, "redirect_uri": redirect_uri})

    def refresh(self, refresh_token: str) -> TokenSet:
        return self._post({"grant_type": "refresh_token", "refresh_token": refresh_token})


class TokenProvider:
    """Her IMAP/SMTP oturumu için taze erişim jetonu verir; süresi dolmadan yeniler, dönen yeni yenileme jetonunu kaydeder."""

    def __init__(self, client: OAuthClient, refresh_token: str, *, on_new_refresh: Callable[[str], None] | None = None,
                 clock: Callable[[], datetime]) -> None:
        self._client, self._refresh, self._on_new, self._clock = client, refresh_token, on_new_refresh, clock
        self._access = ""
        self._expires = 0
        self._lock = threading.Lock()

    def __call__(self) -> str:
        with self._lock:
            now = epoch(self._clock())
            if not self._access or now >= self._expires - EXPIRY_MARGIN:
                tokens = self._client.refresh(self._refresh)
                self._access, self._expires = tokens.access_token, now + tokens.expires_in
                if tokens.refresh_token and tokens.refresh_token != self._refresh:
                    self._refresh = tokens.refresh_token
                    if self._on_new:
                        self._on_new(tokens.refresh_token)
            return self._access


# ---------------------------------------------------------------------------
# state kaydı
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS oauth_state (
    state_hash TEXT PRIMARY KEY, user TEXT NOT NULL, provider TEXT NOT NULL, verifier TEXT NOT NULL, expires_at INTEGER NOT NULL
);
"""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class PendingAuth:
    user: str
    provider: str
    verifier: str


class OAuthStates:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    def create(self, user: str, provider: str, verifier: str, now: datetime) -> str:
        state = secrets.token_urlsafe(32)
        self.conn.execute("DELETE FROM oauth_state WHERE expires_at<=?", (epoch(now),))
        self.conn.execute("INSERT INTO oauth_state VALUES (?,?,?,?,?)", (_digest(state), user, provider, verifier, epoch(now) + STATE_TTL))
        return state

    def consume(self, state: str, now: datetime) -> PendingAuth | None:
        """Tek kullanımlık: bulunursa silinir."""
        row = self.conn.execute("SELECT * FROM oauth_state WHERE state_hash=?", (_digest(state),)).fetchone()
        if row is None:
            return None
        self.conn.execute("DELETE FROM oauth_state WHERE state_hash=?", (row["state_hash"],))
        return PendingAuth(row["user"], row["provider"], row["verifier"]) if row["expires_at"] > epoch(now) else None
