"""Kimlik doğrulama ve kullanıcılar (9.1, 10.3). İş verisinden (kuyruk, talep, görüşme) bağımsızdır.

- Çok kullanıcılı: iki rol, `admin` (kullanıcı, ayar, katalog, fiyat) ve `operator` (talep, kuyruk, devralma).
  İlk yönetici kurulumda `create_admin` ile oluşturulur (`posta yonetici`); varsayılan parola yoktur.
- Yönetici kullanıcı ekleyince sistem rastgele geçici parola üretir ve bir kez gösterir; kullanıcı ilk girişte değiştirmek
  zorundadır. Kullanıcıya e-posta adresi verilirse (ve panelde posta kutusu bağlıysa) geçici parola yerine tek kullanımlık
  kod gönderilir; aynı kod "parolamı unuttum" akışında da kullanılır. Kutu bağlı değilse yönetici sıfırlar.
- Kodlar 6 haneli, 15 dakika geçerli, tek kullanımlık, 5 yanlış denemede iptal; veritabanında yalnız Argon2id özeti durur.
  Aynı adrese saatte en fazla 3 kod verilir. Adres kayıtlı olsun olmasın dışarıya aynı cevap verilir.
- Parola Argon2id ile hashlenir, düz metin hiçbir yerde tutulmaz.
- Oturum belirteci rastgele üretilir, veritabanında yalnız SHA-256 özeti saklanır; çalınan
  veritabanı dosyası geçerli oturum vermez.
- Giriş denemeleri sınırlıdır: aynı istemciden 15 dakikada 5 başarısız deneme, tüm istemcilerden
  toplam 30 başarısız deneme kilitler (dağıtık tahmin denemesini de yavaşlatır).
- Kullanıcı yoksa da parola doğrulaması çalışır (süre farkından kullanıcı adı sızmasın).
- Eski tek yönetici tablosu (`auth_admin`) ilk açılışta `auth_user`a taşınır; iş tabloları kimlik tablosuna dokunmaz.

Kendi tablolarını kendi bağlantısında kurar; isterse iş verisiyle aynı dosyada, isterse ayrı dosyada durur.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from ..db import epoch
from ..prefilter import _fold
from . import permissions

MIN_PASSWORD_CHARS = 12
MAX_PASSWORD_CHARS = 256
SESSION_HOURS = 12
WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_CLIENT = 5
MAX_FAILURES_TOTAL = 30
CODE_DIGITS = 6
CODE_MINUTES = 15
CODE_MAX_TRIES = 5
CODES_PER_HOUR = 3

_SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_user (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL,
    username_key  TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin','operator')),
    active        INTEGER NOT NULL DEFAULT 1,
    must_change   INTEGER NOT NULL DEFAULT 0,
    created_at    INTEGER NOT NULL,
    email         TEXT NOT NULL DEFAULT '',
    email_key     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS auth_session (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_failure (
    id        INTEGER PRIMARY KEY,
    client_id TEXT NOT NULL,
    at        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_failure_client ON auth_failure(client_id, at);
CREATE TABLE IF NOT EXISTS auth_reset (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    code_hash  TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    tries      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS auth_reset_user ON auth_reset(user_id, created_at);
CREATE TABLE IF NOT EXISTS auth_role (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    name_key    TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    permissions TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);
"""

ROLES = ("admin", "operator")
TEMP_PASSWORD_CHARS = 16

_HASHER = PasswordHasher()
_DUMMY_HASH = _HASHER.hash("posta-asistan-dummy-parola")


class AuthError(Exception):
    """Kimlik doğrulama başarısız (kullanıcıya ayrıntı verilmez)."""


class LockedOut(AuthError):
    """Çok fazla başarısız deneme; `retry_after` saniye sonra tekrar denenebilir."""

    def __init__(self, retry_after: int) -> None:
        super().__init__("çok fazla başarısız deneme")
        self.retry_after = retry_after


class SetupError(ValueError):
    """Hesap kurulumu geçersiz (zayıf parola, hesap zaten var)."""


@dataclass(frozen=True)
class Principal:
    id: int
    username: str
    role: str
    must_change: bool
    role_id: int | None = None          # özel rol (role='operator' ile saklanır; yerleşik operatörde None)
    role_name: str = ""
    perms: dict = field(default_factory=dict)  # özel rolün izinleri

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def custom(self) -> bool:
        """Yöneticinin tanımladığı özel rol (izinler alan alan denetlenir)."""
        return self.role_id is not None


@dataclass(frozen=True)
class UserRow:
    username: str
    role: str
    active: bool
    must_change: bool
    created_at: int
    email: str = ""
    role_id: int | None = None
    role_name: str = ""


@dataclass(frozen=True)
class Session:
    token: str
    expires_at: int


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def key_of(name: str) -> str:
    return _fold(name)


class AdminAuth:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)
        self._migrate()

    def _migrate(self) -> None:
        """Eski sürümlerden: oturum tablosuna user_id ekler; tek yönetici tablosunu auth_user'a taşır."""
        ucols = {r[1] for r in self.conn.execute("PRAGMA table_info(auth_user)")}
        if "email" not in ucols:
            self.conn.execute("ALTER TABLE auth_user ADD COLUMN email TEXT NOT NULL DEFAULT ''")
            self.conn.execute("ALTER TABLE auth_user ADD COLUMN email_key TEXT NOT NULL DEFAULT ''")
        if "role_id" not in ucols:
            self.conn.execute("ALTER TABLE auth_user ADD COLUMN role_id INTEGER")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS auth_user_email ON auth_user(email_key) WHERE email_key!=''")
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(auth_session)")}
        if "user_id" not in cols:
            self.conn.execute("ALTER TABLE auth_session ADD COLUMN user_id INTEGER NOT NULL DEFAULT 0")
        old = self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='auth_admin'").fetchone()
        if old and not self.conn.execute("SELECT 1 FROM auth_user").fetchone():
            row = self.conn.execute("SELECT username, password_hash, created_at FROM auth_admin WHERE id=1").fetchone()
            if row:
                self.conn.execute(
                    "INSERT INTO auth_user(username, username_key, password_hash, role, created_at) VALUES (?,?,?,'admin',?)",
                    (row["username"], row["username"].lower(), row["password_hash"], row["created_at"]))
                self.conn.execute("DELETE FROM auth_session WHERE user_id=0")  # eski oturumlar kullanıcıya bağlı değil

    # --- kurulum ve kullanıcı yönetimi ------------------------------------

    @staticmethod
    def _check_username(username: str) -> str:
        username = username.strip()
        if not (3 <= len(username) <= 64):
            raise SetupError("kullanıcı adı 3-64 karakter olmalı")
        if any(c.isspace() or c in "/\\<>" for c in username):
            raise SetupError("kullanıcı adı boşluk veya / \\ < > içeremez")
        return username

    @staticmethod
    def _check_email(email: str) -> str:
        email = email.strip()
        if not re.fullmatch(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email) or len(email) > 254:
            raise SetupError("e-posta adresi geçersiz")
        return email

    @staticmethod
    def _check_password(password: str, username: str = "") -> None:
        if not (MIN_PASSWORD_CHARS <= len(password) <= MAX_PASSWORD_CHARS):
            raise SetupError(f"parola {MIN_PASSWORD_CHARS}-{MAX_PASSWORD_CHARS} karakter olmalı")
        if username and password.lower() == username.lower():
            raise SetupError("parola kullanıcı adıyla aynı olamaz")

    def has_admin(self) -> bool:
        return self.conn.execute("SELECT 1 FROM auth_user WHERE role='admin'").fetchone() is not None

    def create_admin(self, username: str, password: str, now: datetime) -> None:
        """İlk yönetici (kurulum). Yönetici varsa reddedilir; sonrası `create_user` ile."""
        username = self._check_username(username)
        self._check_password(password, username)
        if self.conn.execute("SELECT 1 FROM auth_user").fetchone():
            raise SetupError("yönetici hesabı zaten var")
        self.conn.execute(
            "INSERT INTO auth_user(username, username_key, password_hash, role, created_at) VALUES (?,?,?,'admin',?)",
            (username, username.lower(), _HASHER.hash(password), epoch(now)))

    @staticmethod
    def _temp_password() -> str:
        return secrets.token_urlsafe(TEMP_PASSWORD_CHARS)[:TEMP_PASSWORD_CHARS]

    def create_user(self, username: str, role: str, now: datetime, email: str = "", role_id: int | None = None) -> str:
        """Kullanıcı ekler; rastgele geçici parolayı döner (yalnız bir kez gösterilir, ilk girişte değiştirilir)."""
        username = self._check_username(username)
        if role not in ROLES:
            raise SetupError("rol admin veya operator olmalı")
        if role_id is not None:
            role = "operator"
            self._role_row(role_id)
        if self.conn.execute("SELECT 1 FROM auth_user WHERE username_key=?", (username.lower(),)).fetchone():
            raise SetupError("bu kullanıcı adı zaten var")
        email = self._check_email(email) if email.strip() else ""
        if email:
            self._email_free(email)
        temp = self._temp_password()
        self.conn.execute(
            "INSERT INTO auth_user(username, username_key, password_hash, role, must_change, created_at, email, email_key, role_id)"
            " VALUES (?,?,?,?,1,?,?,?,?)",
            (username, username.lower(), _HASHER.hash(temp), role, epoch(now), email, email.lower(), role_id))
        return temp

    def _email_free(self, email: str, except_id: int = 0) -> None:
        key = email.lower()
        if self.conn.execute("SELECT 1 FROM auth_user WHERE (email_key=? OR username_key=?) AND id!=?",
                             (key, key, except_id)).fetchone():
            raise SetupError("bu e-posta adresi başka bir hesapta kayıtlı")

    def set_email(self, username: str, email: str) -> None:
        """Adresi kaydeder; boş verilirse kaldırır (kaldırılınca e-postayla sıfırlama kapanır)."""
        row = self._user(username)
        email = self._check_email(email) if email.strip() else ""
        if email:
            self._email_free(email, row["id"])
        self.conn.execute("UPDATE auth_user SET email=?, email_key=? WHERE id=?", (email, email.lower(), row["id"]))

    def email_of(self, username: str) -> str:
        return self._user(username)["email"]

    def _user(self, username: str) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM auth_user WHERE username_key=?", (username.strip().lower(),)).fetchone()
        if row is None:
            raise SetupError("kullanıcı bulunamadı")
        return row

    def _would_leave_no_admin(self, row: sqlite3.Row) -> bool:
        if row["role"] != "admin" or not row["active"]:
            return False
        others = self.conn.execute("SELECT COUNT(*) FROM auth_user WHERE role='admin' AND active=1 AND id!=?",
                                   (row["id"],)).fetchone()[0]
        return others == 0

    def list_users(self) -> list[UserRow]:
        return [UserRow(r["username"], r["role"], bool(r["active"]), bool(r["must_change"]), r["created_at"], r["email"],
                        r["role_id"], r["role_name"] or "")
                for r in self.conn.execute("SELECT u.*, r.name AS role_name FROM auth_user u LEFT JOIN auth_role r ON r.id=u.role_id ORDER BY u.id")]

    def usernames(self) -> list[str]:
        """Atanabilecek (etkin) kullanıcılar."""
        return [r["username"] for r in self.conn.execute("SELECT username FROM auth_user WHERE active=1 ORDER BY id")]

    def set_active(self, username: str, active: bool) -> None:
        row = self._user(username)
        if not active and self._would_leave_no_admin(row):
            raise SetupError("son etkin yönetici kapatılamaz")
        self.conn.execute("UPDATE auth_user SET active=? WHERE id=?", (1 if active else 0, row["id"]))
        if not active:
            self.conn.execute("DELETE FROM auth_session WHERE user_id=?", (row["id"],))

    def set_role(self, username: str, role: str, role_id: int | None = None) -> None:
        if role not in ROLES:
            raise SetupError("rol admin veya operator olmalı")
        if role_id is not None:
            role = "operator"
            self._role_row(role_id)
        row = self._user(username)
        if role != "admin" and self._would_leave_no_admin(row):
            raise SetupError("son etkin yöneticinin rolü düşürülemez")
        self.conn.execute("UPDATE auth_user SET role=?, role_id=? WHERE id=?", (role, role_id if role != "admin" else None, row["id"]))

    # --- özel roller ---------------------------------------------------------

    def _role_row(self, role_id: int) -> sqlite3.Row:
        row = self.conn.execute("SELECT * FROM auth_role WHERE id=?", (role_id,)).fetchone()
        if row is None:
            raise SetupError("böyle bir rol yok")
        return row

    @staticmethod
    def _role_dict(r: sqlite3.Row, users: int) -> dict:
        return {"id": r["id"], "name": r["name"], "description": r["description"],
                "permissions": json.loads(r["permissions"]), "user_count": users, "created_at": r["created_at"]}

    def list_roles(self) -> list[dict]:
        counts = {r[0]: r[1] for r in self.conn.execute("SELECT role_id, COUNT(*) FROM auth_user WHERE role_id IS NOT NULL GROUP BY role_id")}
        return [self._role_dict(r, counts.get(r["id"], 0)) for r in self.conn.execute("SELECT * FROM auth_role ORDER BY name_key")]

    def _role_input(self, name: str, description: str, perms: object, except_id: int = 0) -> tuple[str, str, dict]:
        try:
            name = permissions.check_name(name)
            clean = permissions.validate(perms)
        except permissions.RoleError as exc:
            raise SetupError(str(exc)) from None
        description = " ".join(str(description).split())
        if len(description) > permissions.MAX_DESCRIPTION:
            raise SetupError(f"açıklama en fazla {permissions.MAX_DESCRIPTION} karakter olabilir")
        key = _fold(name)
        if key in ("yonetici", "operator", "admin") or self.conn.execute(
                "SELECT 1 FROM auth_role WHERE name_key=? AND id!=?", (key, except_id)).fetchone():
            raise SetupError("bu ada sahip bir rol zaten var")
        return name, description, clean

    def create_role(self, name: str, description: str, perms: object, now: datetime) -> int:
        if self.conn.execute("SELECT COUNT(*) FROM auth_role").fetchone()[0] >= permissions.MAX_ROLES:
            raise SetupError(f"en fazla {permissions.MAX_ROLES} rol tanımlanabilir")
        name, description, clean = self._role_input(name, description, perms)
        cur = self.conn.execute("INSERT INTO auth_role(name, name_key, description, permissions, created_at) VALUES (?,?,?,?,?)",
                                (name, key_of(name), description, json.dumps(clean), epoch(now)))
        return int(cur.lastrowid)

    def update_role(self, role_id: int, name: str, description: str, perms: object) -> None:
        self._role_row(role_id)
        name, description, clean = self._role_input(name, description, perms, except_id=role_id)
        self.conn.execute("UPDATE auth_role SET name=?, name_key=?, description=?, permissions=? WHERE id=?",
                          (name, key_of(name), description, json.dumps(clean), role_id))

    def delete_role(self, role_id: int) -> None:
        self._role_row(role_id)
        if self.conn.execute("SELECT 1 FROM auth_user WHERE role_id=?", (role_id,)).fetchone():
            raise SetupError("bu role atanmış kullanıcılar var; önce onların rolünü değiştirin")
        self.conn.execute("DELETE FROM auth_role WHERE id=?", (role_id,))

    def reset_password(self, username: str) -> str:
        """Yeni geçici parola üretir, kullanıcının oturumlarını kapatır, ilk girişte değiştirme zorunlu olur."""
        row = self._user(username)
        temp = self._temp_password()
        self.conn.execute("UPDATE auth_user SET password_hash=?, must_change=1 WHERE id=?", (_HASHER.hash(temp), row["id"]))
        self.conn.execute("DELETE FROM auth_session WHERE user_id=?", (row["id"],))
        return temp

    def change_password(self, username: str, current: str, new: str, keep_token: str | None = None) -> None:
        """Kullanıcı kendi parolasını değiştirir; mevcut parola doğrulanır, diğer oturumları kapanır."""
        row = self._user(username)
        try:
            _HASHER.verify(row["password_hash"], current[:MAX_PASSWORD_CHARS])
        except (VerificationError, InvalidHashError):
            raise AuthError("mevcut parola hatalı") from None
        self._check_password(new, row["username"])
        if new == current:
            raise SetupError("yeni parola eskisiyle aynı olamaz")
        self.conn.execute("UPDATE auth_user SET password_hash=?, must_change=0 WHERE id=?", (_HASHER.hash(new), row["id"]))
        self.conn.execute("DELETE FROM auth_session WHERE user_id=? AND token_hash!=?",
                          (row["id"], _digest(keep_token) if keep_token else ""))

    # --- giriş ------------------------------------------------------------

    def _failures(self, client_id: str | None, now: datetime) -> tuple[int, int]:
        """(en eski başarısızlık zamanı, sayı) — pencere içinde."""
        since = epoch(now) - WINDOW_SECONDS
        if client_id is None:
            row = self.conn.execute("SELECT MIN(at), COUNT(*) FROM auth_failure WHERE at>?", (since,)).fetchone()
        else:
            row = self.conn.execute(
                "SELECT MIN(at), COUNT(*) FROM auth_failure WHERE client_id=? AND at>?", (client_id, since)
            ).fetchone()
        return (row[0] or 0, row[1])

    def _check_lock(self, client_id: str, now: datetime) -> None:
        for scope, limit in ((client_id, MAX_FAILURES_PER_CLIENT), (None, MAX_FAILURES_TOTAL)):
            oldest, count = self._failures(scope, now)
            if count >= limit:
                raise LockedOut(max(1, oldest + WINDOW_SECONDS - epoch(now)))

    def login(self, username: str, password: str, client_id: str, now: datetime) -> Session:
        self._check_lock(client_id, now)
        key = username.strip().lower()
        row = self.conn.execute("SELECT * FROM auth_user WHERE username_key=?", (key,)).fetchone()
        if row is None and "@" in key:
            row = self.conn.execute("SELECT * FROM auth_user WHERE email_key=?", (key,)).fetchone()
        usable = row is not None and bool(row["active"])
        stored = row["password_hash"] if usable else _DUMMY_HASH
        try:
            _HASHER.verify(stored, password[:MAX_PASSWORD_CHARS])
            valid = usable
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid:
            self.conn.execute("INSERT INTO auth_failure(client_id, at) VALUES (?,?)", (client_id, epoch(now)))
            raise AuthError("kullanıcı adı veya parola hatalı")
        self.conn.execute("DELETE FROM auth_failure WHERE client_id=?", (client_id,))
        if _HASHER.check_needs_rehash(stored):
            self.conn.execute("UPDATE auth_user SET password_hash=? WHERE id=?", (_HASHER.hash(password), row["id"]))
        return self._new_session(row["id"], now)

    # --- e-posta kodu (parolamı unuttum, davet) ------------------------------

    def issue_code(self, email: str, now: datetime) -> tuple[str, str] | None:
        """Kayıtlı ve etkin hesap için kod üretir: (kod, kullanıcı adı). Adres kayıtsızsa ya da saatlik sınır dolmuşsa None
        (çağıran dışarıya yine aynı cevabı verir; hesabın var olup olmadığı sızmaz)."""
        key = email.strip().lower()
        row = self.conn.execute("SELECT * FROM auth_user WHERE email_key=? AND active=1", (key,)).fetchone() if key else None
        if row is None:
            return None
        recent = self.conn.execute("SELECT COUNT(*) FROM auth_reset WHERE user_id=? AND created_at>?",
                                   (row["id"], epoch(now) - 3600)).fetchone()[0]
        if recent >= CODES_PER_HOUR:
            return None
        code = f"{secrets.randbelow(10 ** CODE_DIGITS):0{CODE_DIGITS}d}"
        self.conn.execute("DELETE FROM auth_reset WHERE user_id=? AND expires_at<=?", (row["id"], epoch(now)))
        self.conn.execute("INSERT INTO auth_reset(user_id, code_hash, created_at, expires_at) VALUES (?,?,?,?)",
                          (row["id"], _HASHER.hash(code), epoch(now), epoch(now + timedelta(minutes=CODE_MINUTES))))
        return code, row["username"]

    def reset_with_code(self, email: str, code: str, new_password: str, client_id: str, now: datetime) -> str:
        """Kodu doğrular, parolayı belirler, tüm oturumları kapatır; kullanıcı adını döner. Hata ayrıntısı verilmez."""
        self._check_lock(client_id, now)
        key = email.strip().lower()
        row = self.conn.execute("SELECT * FROM auth_user WHERE email_key=? AND active=1", (key,)).fetchone() if key else None
        pending = None
        if row is not None:
            pending = self.conn.execute(
                "SELECT * FROM auth_reset WHERE user_id=? AND expires_at>? AND tries<? ORDER BY id DESC LIMIT 1",
                (row["id"], epoch(now), CODE_MAX_TRIES)).fetchone()
        stored = pending["code_hash"] if pending else _DUMMY_HASH
        try:
            _HASHER.verify(stored, code.strip()[:32])
            valid = pending is not None
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid:
            self.conn.execute("INSERT INTO auth_failure(client_id, at) VALUES (?,?)", (client_id, epoch(now)))
            if pending is not None:
                self.conn.execute("UPDATE auth_reset SET tries=tries+1 WHERE id=?", (pending["id"],))
            raise AuthError("kod hatalı veya süresi dolmuş")
        self._check_password(new_password, row["username"])
        self.conn.execute("UPDATE auth_user SET password_hash=?, must_change=0 WHERE id=?",
                          (_HASHER.hash(new_password), row["id"]))
        self.conn.execute("DELETE FROM auth_reset WHERE user_id=?", (row["id"],))
        self.conn.execute("DELETE FROM auth_session WHERE user_id=?", (row["id"],))
        self.conn.execute("DELETE FROM auth_failure WHERE client_id=?", (client_id,))
        return row["username"]

    # --- oturum -----------------------------------------------------------

    def _new_session(self, user_id: int, now: datetime) -> Session:
        token = secrets.token_urlsafe(32)
        expires = epoch(now + timedelta(hours=SESSION_HOURS))
        self.conn.execute("DELETE FROM auth_session WHERE expires_at<=?", (epoch(now),))
        self.conn.execute(
            "INSERT INTO auth_session(token_hash, user_id, created_at, expires_at) VALUES (?,?,?,?)",
            (_digest(token), user_id, epoch(now), expires),
        )
        return Session(token, expires)

    def principal_for(self, token: str | None, now: datetime) -> Principal | None:
        """Oturum geçerli ve kullanıcı etkinse kimlik, değilse None."""
        if not token:
            return None
        row = self.conn.execute(
            "SELECT u.id, u.username, u.role, u.must_change, u.role_id, r.name AS role_name, r.permissions AS perms "
            "FROM auth_session s JOIN auth_user u ON u.id=s.user_id LEFT JOIN auth_role r ON r.id=u.role_id "
            "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1", (_digest(token), epoch(now))).fetchone()
        if not row:
            return None
        custom = row["role_id"] is not None and row["perms"] is not None  # silinmiş rol: izinsiz (yalnız açık uçlar)
        return Principal(row["id"], row["username"], row["role"], bool(row["must_change"]), row["role_id"],
                         row["role_name"] or "", json.loads(row["perms"]) if custom else {})

    def username_for(self, token: str | None, now: datetime) -> str | None:
        p = self.principal_for(token, now)
        return p.username if p else None

    @staticmethod
    def csrf_token(session_token: str) -> str:
        """Oturuma bağlı CSRF belirteci. Oturum çerezi HttpOnly olduğundan sayfa bunu `/api/me` ile alır,
        veri değiştiren isteklerde `X-CSRF-Token` başlığıyla geri yollar. Başka bir site bunu okuyamaz."""
        return hashlib.sha256(("csrf:" + session_token).encode("utf-8")).hexdigest()

    def logout(self, token: str | None) -> None:
        if token:
            self.conn.execute("DELETE FROM auth_session WHERE token_hash=?", (_digest(token),))
