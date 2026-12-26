"""Panel ayarları ve API anahtarlarının güvenli saklanması (9.5).

- Düz ayarlar (`provider`, `model`) `app_setting` tablosunda durur.
- API anahtarları Fernet (AES-128-CBC + HMAC) ile şifrelenip `app_secret` tablosuna yazılır. Şifreleme anahtarı
  (ana anahtar) veritabanında DEĞİL, ortam değişkenindedir (`POSTA_ANAHTAR`): veritabanı dosyası tek başına çalınsa
  anahtarlar açılmaz. Ana anahtar kurulumda bir kez üretilir (`generate_master_key`), kayıp olursa kayıtlı anahtarlar
  okunamaz ve panelden yeniden girilir.
- Yanlış ana anahtarla açılan bir veritabanında kayıtlı anahtarlar sessizce ezilmesin diye bir doğrulama değeri tutulur.
- Ekranda yalnız son 4 hane görünür. Anahtar hiçbir hata mesajına, loga veya API cevabına girmez.
"""

from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass, replace

from cryptography.fernet import Fernet, InvalidToken

import json
from urllib.parse import urlsplit

from .providers import EFFORTS, ProviderConfig, available_providers

LAYERS = ("anlama", "cila")  # model çağıran katmanlar; panelde her biri ayrı model/efor alabilir


ENV_MASTER_KEY = "POSTA_ANAHTAR"
_CHECK_NAME = "__ana_anahtar_kontrol__"
_CHECK_VALUE = "posta-asistan"
MAX_KEY_CHARS = 512

_SCHEMA = """
CREATE TABLE IF NOT EXISTS app_setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS app_secret (name TEXT PRIMARY KEY, ciphertext BLOB NOT NULL, last4 TEXT NOT NULL DEFAULT '');
"""


class SecretsUnavailable(RuntimeError):
    """Ana anahtar yok ya da bu veritabanına ait değil; anahtar saklanamaz/okunamaz."""


def generate_master_key() -> str:
    return Fernet.generate_key().decode("ascii")


@dataclass(frozen=True)
class KeyStatus:
    provider: str
    is_set: bool
    last4: str


class SettingsStore:
    def __init__(self, conn: sqlite3.Connection, master_key: str | None = None) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)
        raw = master_key if master_key is not None else os.environ.get(ENV_MASTER_KEY, "")
        self._fernet: Fernet | None = None
        self.problem = ""
        if not raw.strip():
            self.problem = f"{ENV_MASTER_KEY} ortam değişkeni yok: API anahtarı saklanamaz"
            return
        try:
            fernet = Fernet(raw.strip().encode("ascii"))
        except (ValueError, UnicodeEncodeError):
            self.problem = f"{ENV_MASTER_KEY} geçersiz (Fernet anahtarı değil)"
            return
        check = conn.execute("SELECT ciphertext FROM app_secret WHERE name=?", (_CHECK_NAME,)).fetchone()
        if check is None:
            conn.execute("INSERT INTO app_secret(name, ciphertext, last4) VALUES (?,?,'')",
                         (_CHECK_NAME, fernet.encrypt(_CHECK_VALUE.encode())))
        else:
            try:
                if fernet.decrypt(bytes(check["ciphertext"])).decode() != _CHECK_VALUE:
                    raise InvalidToken
            except InvalidToken:
                self.problem = f"{ENV_MASTER_KEY} bu veritabanını açmıyor (başka bir anahtarla kurulmuş)"
                return
        self._fernet = fernet

    @property
    def secrets_ready(self) -> bool:
        return self._fernet is not None

    def _need(self) -> Fernet:
        if self._fernet is None:
            raise SecretsUnavailable(self.problem)
        return self._fernet

    # --- düz ayarlar ------------------------------------------------------

    def get(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM app_setting WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def put(self, key: str, value: str) -> None:
        self.conn.execute("INSERT INTO app_setting(key, value) VALUES (?,?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # --- API anahtarları ----------------------------------------------------

    @staticmethod
    def _name(provider: str) -> str:
        return f"api_key:{provider}"

    def set_api_key(self, provider: str, api_key: str) -> None:
        fernet = self._need()
        api_key = api_key.strip()
        if provider not in {p.id for p in available_providers()}:
            raise ValueError("bilinmeyen sağlayıcı")
        if not (8 <= len(api_key) <= MAX_KEY_CHARS) or any(c.isspace() for c in api_key):
            raise ValueError("API anahtarı geçersiz görünüyor (boşluk içermemeli, en az 8 karakter)")
        self.conn.execute(
            "INSERT INTO app_secret(name, ciphertext, last4) VALUES (?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext, last4=excluded.last4",
            (self._name(provider), fernet.encrypt(api_key.encode("utf-8")), api_key[-4:]))

    def delete_api_key(self, provider: str) -> bool:
        return bool(self.conn.execute("DELETE FROM app_secret WHERE name=?", (self._name(provider),)).rowcount)

    def key_status(self) -> list[KeyStatus]:
        rows = {r["name"]: r["last4"] for r in self.conn.execute("SELECT name, last4 FROM app_secret")}
        return [KeyStatus(p.id, self._name(p.id) in rows, rows.get(self._name(p.id), "")) for p in available_providers()]

    def api_key(self, provider: str) -> str | None:
        """Çözülmüş anahtar; yalnız model çağrısı kuracak kod kullanır, API cevabına asla girmez."""
        row = self.conn.execute("SELECT ciphertext FROM app_secret WHERE name=?", (self._name(provider),)).fetchone()
        if row is None:
            return None
        try:
            return self._need().decrypt(bytes(row["ciphertext"])).decode("utf-8")
        except InvalidToken as exc:
            raise SecretsUnavailable("kayıtlı anahtar çözülemedi") from exc

    # --- webhook adresi (jeton içerebilir, şifreli saklanır) -------------------

    def set_webhook(self, url: str) -> str:
        from urllib.parse import urlparse

        fernet = self._need()
        self.conn.execute(
            "INSERT INTO app_secret(name, ciphertext, last4) VALUES ('webhook_url',?,?) "
            "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext, last4=excluded.last4",
            (fernet.encrypt(url.encode("utf-8")), (urlparse(url).hostname or "")[:100]))
        return urlparse(url).hostname or ""

    def webhook(self) -> str | None:
        row = self.conn.execute("SELECT ciphertext FROM app_secret WHERE name='webhook_url'").fetchone()
        if row is None:
            return None
        try:
            return self._need().decrypt(bytes(row["ciphertext"])).decode("utf-8")
        except InvalidToken as exc:
            raise SecretsUnavailable("kayıtlı webhook adresi çözülemedi") from exc

    def webhook_host(self) -> str:
        """Ekranda yalnız alan adı görünür (adresin yol kısmı jeton taşıyabilir)."""
        row = self.conn.execute("SELECT last4 FROM app_secret WHERE name='webhook_url'").fetchone()
        return row["last4"] if row else ""

    def delete_webhook(self) -> bool:
        return bool(self.conn.execute("DELETE FROM app_secret WHERE name='webhook_url'").rowcount)

    # --- mail kutusu (IMAP/SMTP) ------------------------------------------------

    _MAILBOX_FIELDS = ("imap_host", "imap_port", "smtp_host", "smtp_port", "username", "from_address", "from_name", "folder")

    def set_mailbox(self, values: dict[str, object], password: str | None) -> None:
        """Parola boşsa kayıtlı parola korunur. Değerler `MailboxConfig` ile doğrulanır; parola ayrı, şifreli saklanır."""
        import json

        from .mailbox import MailboxConfig

        fernet = self._need()
        known = {k: values[k] for k in self._MAILBOX_FIELDS if k in values and values[k] not in (None, "")}
        pw = password or self._mailbox_password()
        if not pw:
            raise ValueError("parola gerekli")
        MailboxConfig(password=pw, **known)  # doğrulama; hata ValueError olarak çıkar
        self.put("mailbox", json.dumps(known, ensure_ascii=False))
        self.conn.execute("DELETE FROM app_setting WHERE key='oauth'")  # parola kipine geçildi
        self.conn.execute("DELETE FROM app_secret WHERE name IN ('oauth_refresh','oauth_client_secret')")
        if password:
            self.conn.execute(
                "INSERT INTO app_secret(name, ciphertext, last4) VALUES ('mailbox_password',?,'') "
                "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext", (fernet.encrypt(password.encode("utf-8")),))

    def _mailbox_password(self) -> str | None:
        row = self.conn.execute("SELECT ciphertext FROM app_secret WHERE name='mailbox_password'").fetchone()
        if row is None:
            return None
        try:
            return self._need().decrypt(bytes(row["ciphertext"])).decode("utf-8")
        except InvalidToken as exc:
            raise SecretsUnavailable("kayıtlı mail parolası çözülemedi") from exc

    def mailbox_values(self) -> dict[str, object] | None:
        """Parolasız ayarlar (ekranda gösterilebilir); yoksa None."""
        import json

        raw = self.get("mailbox", "")
        return json.loads(raw) if raw else None

    def mailbox_config(self, *, oauth_transport=None, clock=None):
        """Çalıştırıcının kullanacağı tam yapılandırma; ayar veya kimlik bilgisi (parola ya da OAuth bağlantısı) yoksa None."""
        from datetime import datetime, timezone

        from .mailbox import MailboxConfig

        values = self.mailbox_values()
        if not values:
            return None
        oauth = self.oauth_values()
        if oauth:  # OAuth kipi: parola yok, her oturumda taze erişim jetonu
            refresh, secret = self._secret("oauth_refresh"), self._secret("oauth_client_secret")
            if not (refresh and secret):
                return None
            from .oauth import OAuthClient, PROVIDERS, TokenProvider

            client = OAuthClient(PROVIDERS[oauth["provider"]], oauth["client_id"], secret, oauth.get("tenant", "organizations"),
                                 oauth_transport)
            provider = TokenProvider(client, refresh, on_new_refresh=self.set_oauth_refresh,
                                     clock=clock or (lambda: datetime.now(timezone.utc)))
            return MailboxConfig(password="", token_provider=provider, **values)
        pw = self._mailbox_password()
        return MailboxConfig(password=pw, **values) if pw else None

    # --- stok gösterimi: müşteriye stok nasıl söylenir ---------------------------

    STOCK_MODES = ("kesin", "bant", "soyleme")
    DEFAULT_STOCK_MODE, DEFAULT_LOW_STOCK = "bant", 10.0

    def stock_display(self) -> tuple[str, float]:
        """(kip, "sınırlı" eşiği). Ayar yoksa varsayılan: bant (var / sınırlı / yok; stok sayısı söylenmez)."""
        raw = self.get("stock_display", "")
        try:
            data = json.loads(raw) if raw else {}
            mode, low = str(data.get("mode", self.DEFAULT_STOCK_MODE)), float(data.get("low", self.DEFAULT_LOW_STOCK))
        except (ValueError, TypeError, AttributeError):
            return self.DEFAULT_STOCK_MODE, self.DEFAULT_LOW_STOCK
        return (mode, low) if mode in self.STOCK_MODES and 0 < low <= 1e9 else (self.DEFAULT_STOCK_MODE, self.DEFAULT_LOW_STOCK)

    def set_stock_display(self, mode: str, low: float) -> None:
        if mode not in self.STOCK_MODES:
            raise ValueError("stok gösterimi geçersiz")
        if not 0 < low <= 1e9:
            raise ValueError("\"sınırlı\" eşiği 0'dan büyük olmalı")
        self.put("stock_display", json.dumps({"mode": mode, "low": low}))

    # --- bağlayıcı (harici stok/ürün veritabanı) parolası ------------------------

    MAX_CONNECTOR_SECRET = 500

    def connector_secret_set(self) -> bool:
        return self.conn.execute("SELECT 1 FROM app_secret WHERE name='connector_password'").fetchone() is not None

    def connector_secret(self) -> str | None:
        return self._secret("connector_password")

    def set_connector_secret(self, value: str) -> None:
        if not value or len(value) > self.MAX_CONNECTOR_SECRET or any(ord(c) < 32 for c in value):
            raise ValueError("bağlantı parolası boş, çok uzun veya geçersiz karakter içeriyor")
        self._put_secret("connector_password", value)

    def delete_connector_secret(self) -> None:
        self.conn.execute("DELETE FROM app_secret WHERE name='connector_password'")

    # --- OAuth bağlantısı (Gmail / Microsoft 365) --------------------------------

    def _secret(self, name: str) -> str | None:
        row = self.conn.execute("SELECT ciphertext FROM app_secret WHERE name=?", (name,)).fetchone()
        if row is None:
            return None
        try:
            return self._need().decrypt(bytes(row["ciphertext"])).decode("utf-8")
        except InvalidToken as exc:
            raise SecretsUnavailable("kayıtlı OAuth bilgisi çözülemedi") from exc

    def _put_secret(self, name: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO app_secret(name, ciphertext, last4) VALUES (?,?,'') "
            "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext", (name, self._need().encrypt(value.encode("utf-8"))))

    def oauth_values(self) -> dict[str, str] | None:
        import json

        raw = self.get("oauth", "")
        return json.loads(raw) if raw else None

    def set_oauth(self, *, provider: str, client_id: str, client_secret: str | None, tenant: str, public_url: str, username: str) -> None:
        """OAuth ayarlarını kaydeder (kimlik doğrulanıncaya kadar bağlı sayılmaz). Mail kutusu sunucuları sağlayıcıdan gelir."""
        import json

        from .mailbox import MailboxConfig
        from .oauth import PROVIDERS, validate_public_url, validate_tenant

        self._need()
        if provider not in PROVIDERS:
            raise ValueError("bilinmeyen sağlayıcı")
        info = PROVIDERS[provider]
        client_id = client_id.strip()
        if not (8 <= len(client_id) <= 300) or any(c.isspace() for c in client_id):
            raise ValueError("istemci kimliği (client id) geçersiz görünüyor")
        secret = client_secret or self._secret("oauth_client_secret")
        if not secret or len(secret) > 500:
            raise ValueError("istemci sırrı (client secret) gerekli")
        values = {"imap_host": info.imap_host, "smtp_host": info.smtp_host, "smtp_port": info.smtp_port, "username": username.strip()}
        MailboxConfig(password="x", **values)  # doğrulama
        self.put("oauth", json.dumps({"provider": provider, "client_id": client_id, "tenant": validate_tenant(tenant),
                                      "public_url": validate_public_url(public_url)}))
        self.put("mailbox", json.dumps(values))
        if client_secret:
            self._put_secret("oauth_client_secret", client_secret)
        self.conn.execute("DELETE FROM app_secret WHERE name IN ('oauth_refresh','mailbox_password')")  # yeni ayar: yeniden bağlanılır

    def set_oauth_refresh(self, token: str) -> None:
        self._put_secret("oauth_refresh", token)

    def oauth_connected(self) -> bool:
        return self.conn.execute("SELECT 1 FROM app_secret WHERE name='oauth_refresh'").fetchone() is not None

    def oauth_secret_set(self) -> bool:
        return self.conn.execute("SELECT 1 FROM app_secret WHERE name='oauth_client_secret'").fetchone() is not None

    def oauth_client(self, transport=None):
        """Yetkilendirme kodu değişimi için istemci; ayar yoksa None."""
        from .oauth import OAuthClient, PROVIDERS

        oauth, secret = self.oauth_values(), self._secret("oauth_client_secret")
        if not oauth or not secret:
            return None
        return OAuthClient(PROVIDERS[oauth["provider"]], oauth["client_id"], secret, oauth.get("tenant", "organizations"), transport)

    def credentials_fingerprint(self) -> str:
        """Kayıtlı mail kimlik bilgisi değişti mi (yeniden bağlanma, parola değişimi) — önbelleği geçersiz kılmak için."""
        import hashlib

        rows = self.conn.execute("SELECT ciphertext FROM app_secret WHERE name IN ('oauth_refresh','mailbox_password','oauth_client_secret') ORDER BY name").fetchall()
        return hashlib.sha256(b"".join(bytes(r[0]) for r in rows)).hexdigest()[:16]

    def delete_oauth(self) -> bool:
        self.conn.execute("DELETE FROM app_secret WHERE name IN ('oauth_refresh','oauth_client_secret')")
        self.conn.execute("DELETE FROM app_setting WHERE key='mailbox'")
        return bool(self.conn.execute("DELETE FROM app_setting WHERE key='oauth'").rowcount)

    def mailbox_password_set(self) -> bool:
        return self.conn.execute("SELECT 1 FROM app_secret WHERE name='mailbox_password'").fetchone() is not None or self.oauth_connected()

    def delete_mailbox(self) -> bool:
        self.conn.execute("DELETE FROM app_secret WHERE name='mailbox_password'")
        return bool(self.conn.execute("DELETE FROM app_setting WHERE key='mailbox'").rowcount)

    # --- katalog eşitleme (14.1) ----------------------------------------------------

    def set_catalog_sync(self, config: dict[str, object], auth_header: str | None) -> None:
        import json

        if auth_header and (len(auth_header) > 500 or "\n" in auth_header or "\r" in auth_header):
            raise ValueError("Authorization değeri geçersiz")
        self.put("catalog_sync", json.dumps(config, ensure_ascii=False))
        if auth_header:
            self._put_secret("catalog_auth", auth_header)
        elif config.get("kind") not in ("csv_url", "rest"):
            self.conn.execute("DELETE FROM app_secret WHERE name='catalog_auth'")

    def catalog_sync_config(self) -> dict[str, object] | None:
        import json

        raw = self.get("catalog_sync", "")
        return json.loads(raw) if raw else None

    def catalog_auth(self) -> str | None:
        return self._secret("catalog_auth")

    def catalog_auth_set(self) -> bool:
        return self.conn.execute("SELECT 1 FROM app_secret WHERE name='catalog_auth'").fetchone() is not None

    def delete_catalog_sync(self) -> bool:
        self.conn.execute("DELETE FROM app_secret WHERE name='catalog_auth'")
        for key in ("catalog_webhook_digest", "catalog_sync_state", "catalog_sync_last_run"):
            self.conn.execute("DELETE FROM app_setting WHERE key=?", (key,))
        return bool(self.conn.execute("DELETE FROM app_setting WHERE key='catalog_sync'").rowcount)

    # --- sağlayıcı seçimi -------------------------------------------------

    def provider(self) -> tuple[str, str]:
        """(sağlayıcı, model); seçilmemişse varsayılan sağlayıcı ve onun varsayılan modeli."""
        infos = {p.id: p for p in available_providers()}
        chosen = self.get("provider", "")
        if chosen not in infos:
            chosen = next(iter(infos))
        return chosen, self.get("model", "") or infos[chosen].default_model

    def set_provider(self, provider: str, model: str, *, base_url: str = "", effort: str = "off") -> None:
        infos = {p.id: p for p in available_providers()}
        if provider not in infos:
            raise ValueError("bilinmeyen sağlayıcı")
        model = _valid_model(model)
        if effort not in EFFORTS:
            raise ValueError("efor geçersiz")
        base_url = base_url.strip()
        if infos[provider].custom_url and base_url:  # özel sağlayıcıda adres sonradan da girilebilir; girildiyse güvenli olmalı
            base_url = _valid_base_url(base_url)
        self.put("provider", provider)
        self.put("model", model)
        self.put("base_url", base_url if infos[provider].custom_url else "")
        self.put("effort", effort)

    def effort(self) -> str:
        value = self.get("effort", "off")
        return value if value in EFFORTS else "off"

    def base_url(self) -> str:
        return self.get("base_url", "")

    def layers(self) -> dict[str, dict[str, str]]:
        """Katman başına {model, efor}; boş değer "varsayılanı kullan" demektir."""
        try:
            raw = json.loads(self.get("layers", "") or "{}")
        except ValueError:
            raw = {}
        out = {}
        infos = {p.id for p in available_providers()}
        for layer in LAYERS:
            row = raw.get(layer) or {}
            effort = row.get("effort", "")
            prov = str(row.get("provider", ""))
            out[layer] = {"provider": prov if prov in infos else "", "model": str(row.get("model", "")),
                          "effort": effort if effort in EFFORTS else ""}
        return out

    def set_layers(self, layers: dict[str, dict[str, str]]) -> None:
        clean = {}
        for layer, row in layers.items():
            if layer not in LAYERS:
                raise ValueError("bilinmeyen katman")
            model = (row.get("model") or "").strip()
            effort = row.get("effort") or ""
            if effort and effort not in EFFORTS:
                raise ValueError("efor geçersiz")
            prov = (row.get("provider") or "").strip()
            if prov and prov not in {p.id for p in available_providers()}:
                raise ValueError("bilinmeyen sağlayıcı")
            clean[layer] = {"provider": prov, "model": _valid_model(model) if model else "", "effort": effort}
        self.put("layers", json.dumps(clean, ensure_ascii=False))

    def provider_config(self) -> ProviderConfig | None:
        """Seçili sağlayıcı için hazır yapılandırma; anahtar yoksa None. Kuyruk işçisi bunu kullanır."""
        provider, model = self.provider()
        return self.config_for(provider, model, self.effort(), self.base_url())

    def config_for(self, provider: str, model: str = "", effort: str = "off", base_url: str = "") -> ProviderConfig | None:
        """Verilen sağlayıcı için yapılandırma (model boşsa sağlayıcının varsayılanı); anahtar yoksa None."""
        info = {p.id: p for p in available_providers()}[provider]
        key = self.api_key(provider)
        if not key:
            return None
        if info.custom_url and not base_url:
            return None  # özel sağlayıcıda adres girilmeden model çağrısı kurulamaz
        return ProviderConfig(provider, model or info.default_model, key, base_url=base_url or None, effort=effort)

    def layer_configs(self) -> tuple[ProviderConfig, dict[str, ProviderConfig]] | None:
        """(varsayılan yapılandırma, katman başına yapılandırma). Her katman gerekirse ayrı sağlayıcı, model ve efor kullanır.
        Katman için seçilen sağlayıcının anahtarı yoksa None: veri sessizce başka sağlayıcıya gitmez."""
        base = self.provider_config()
        if base is None:
            return None
        out = {}
        for layer, row in self.layers().items():
            if row["provider"] and row["provider"] != base.provider:
                cfg = self.config_for(row["provider"], row["model"], row["effort"] or "off")
                if cfg is None:
                    return None
                out[layer] = cfg
            elif row["model"] or row["effort"]:
                out[layer] = replace(base, model=row["model"] or base.model, effort=row["effort"] or base.effort)
        return base, out


def _valid_model(model: str) -> str:
    model = model.strip()
    if not model or len(model) > 100 or any(c.isspace() for c in model):
        raise ValueError("model adı boş, boşluklu veya çok uzun")
    return model


def _valid_base_url(url: str) -> str:
    """Özel (OpenAI uyumlu) adres: https; yalnız yerel makine için http (örn. Ollama). Kimlik bilgisi içeremez."""
    parts = urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if not parts.hostname or parts.username or parts.password or len(url) > 200 or parts.query or parts.fragment \
            or not (parts.scheme == "https" or (parts.scheme == "http" and local)):
        raise ValueError("adres https:// ile başlamalı (yalnız yerel makinede http olabilir)")
    return url.rstrip("/")
