"""Yönetici kimlik doğrulaması (9.1). İş verisinden (kuyruk, talep, görüşme) bağımsızdır.

- Tek yönetici hesabı. Parola Argon2id ile hashlenir, düz metin hiçbir yerde tutulmaz.
- Varsayılan parola yoktur; hesap kurulumda `create_admin` ile oluşturulur (`posta yonetici`).
- Oturum belirteci rastgele üretilir, veritabanında yalnız SHA-256 özeti saklanır; çalınan
  veritabanı dosyası geçerli oturum vermez.
- Giriş denemeleri sınırlıdır: aynı istemciden 15 dakikada 5 başarısız deneme, tüm istemcilerden
  toplam 30 başarısız deneme kilitler (dağıtık tahmin denemesini de yavaşlatır).
- Kullanıcı yoksa da parola doğrulaması çalışır (süre farkından kullanıcı adı sızmasın).
- Çok kullanıcılı yapıya geçiş: `auth_admin` yerine bir `users` tablosu gelir, oturum tablosu aynı kalır;
  iş tabloları kimlik tablosuna hiç dokunmaz.

Kendi tablolarını kendi bağlantısında kurar; isterse iş verisiyle aynı dosyada, isterse ayrı dosyada durur.
"""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from ..db import epoch

MIN_PASSWORD_CHARS = 12
MAX_PASSWORD_CHARS = 256
SESSION_HOURS = 12
WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_CLIENT = 5
MAX_FAILURES_TOTAL = 30

_SCHEMA = """
CREATE TABLE IF NOT EXISTS auth_admin (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    username      TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_session (
    token_hash TEXT PRIMARY KEY,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_failure (
    id        INTEGER PRIMARY KEY,
    client_id TEXT NOT NULL,
    at        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_failure_client ON auth_failure(client_id, at);
"""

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
class Session:
    token: str
    expires_at: int


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AdminAuth:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(_SCHEMA)

    # --- kurulum ----------------------------------------------------------

    def has_admin(self) -> bool:
        return self.conn.execute("SELECT 1 FROM auth_admin").fetchone() is not None

    def create_admin(self, username: str, password: str, now: datetime) -> None:
        username = username.strip()
        if not (3 <= len(username) <= 64):
            raise SetupError("kullanıcı adı 3-64 karakter olmalı")
        if not (MIN_PASSWORD_CHARS <= len(password) <= MAX_PASSWORD_CHARS):
            raise SetupError(f"parola {MIN_PASSWORD_CHARS}-{MAX_PASSWORD_CHARS} karakter olmalı")
        if password.lower() == username.lower():
            raise SetupError("parola kullanıcı adıyla aynı olamaz")
        if self.has_admin():
            raise SetupError("yönetici hesabı zaten var")
        self.conn.execute(
            "INSERT INTO auth_admin(id, username, password_hash, created_at) VALUES (1,?,?,?)",
            (username, _HASHER.hash(password), epoch(now)),
        )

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
        row = self.conn.execute("SELECT username, password_hash FROM auth_admin WHERE id=1").fetchone()
        stored = row["password_hash"] if row else _DUMMY_HASH
        try:
            _HASHER.verify(stored, password[:MAX_PASSWORD_CHARS])
            valid = row is not None and secrets.compare_digest(row["username"].lower(), username.strip().lower())
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid:
            self.conn.execute("INSERT INTO auth_failure(client_id, at) VALUES (?,?)", (client_id, epoch(now)))
            raise AuthError("kullanıcı adı veya parola hatalı")
        self.conn.execute("DELETE FROM auth_failure WHERE client_id=?", (client_id,))
        if _HASHER.check_needs_rehash(stored):
            self.conn.execute("UPDATE auth_admin SET password_hash=? WHERE id=1", (_HASHER.hash(password),))
        return self._new_session(now)

    # --- oturum -----------------------------------------------------------

    def _new_session(self, now: datetime) -> Session:
        token = secrets.token_urlsafe(32)
        expires = epoch(now + timedelta(hours=SESSION_HOURS))
        self.conn.execute("DELETE FROM auth_session WHERE expires_at<=?", (epoch(now),))
        self.conn.execute(
            "INSERT INTO auth_session(token_hash, created_at, expires_at) VALUES (?,?,?)",
            (_digest(token), epoch(now), expires),
        )
        return Session(token, expires)

    def username_for(self, token: str | None, now: datetime) -> str | None:
        """Oturum geçerliyse yönetici adı, değilse None."""
        if not token:
            return None
        row = self.conn.execute(
            "SELECT 1 FROM auth_session WHERE token_hash=? AND expires_at>?", (_digest(token), epoch(now))
        ).fetchone()
        if not row:
            return None
        admin = self.conn.execute("SELECT username FROM auth_admin WHERE id=1").fetchone()
        return admin["username"] if admin else None

    def usernames(self) -> list[str]:
        """Atanabilecek kullanıcılar. Tek yönetici döneminde tek ad; `users` tablosuna geçince burası değişir."""
        row = self.conn.execute("SELECT username FROM auth_admin WHERE id=1").fetchone()
        return [row["username"]] if row else []

    @staticmethod
    def csrf_token(session_token: str) -> str:
        """Oturuma bağlı CSRF belirteci. Oturum çerezi HttpOnly olduğundan sayfa bunu `/api/me` ile alır,
        veri değiştiren isteklerde `X-CSRF-Token` başlığıyla geri yollar. Başka bir site bunu okuyamaz."""
        return hashlib.sha256(("csrf:" + session_token).encode("utf-8")).hexdigest()

    def logout(self, token: str | None) -> None:
        if token:
            self.conn.execute("DELETE FROM auth_session WHERE token_hash=?", (_digest(token),))

    def change_password(self, new_password: str) -> None:
        """Parolayı değiştirir ve tüm oturumları kapatır."""
        if not (MIN_PASSWORD_CHARS <= len(new_password) <= MAX_PASSWORD_CHARS):
            raise SetupError(f"parola {MIN_PASSWORD_CHARS}-{MAX_PASSWORD_CHARS} karakter olmalı")
        self.conn.execute("UPDATE auth_admin SET password_hash=? WHERE id=1", (_HASHER.hash(new_password),))
        self.conn.execute("DELETE FROM auth_session")
