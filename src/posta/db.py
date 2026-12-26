"""SQLite bağlantısı ve şema. Kuyruk, görüşme ve talep kayıtları aynı dosyada durur.

- Tüm yazmalar kısa işlemlerdir (`BEGIN IMMEDIATE`), bu yüzden iki işlem aynı satırı
  alamaz. Dosya veritabanında WAL açılır; bellek içi (`:memory:`) test için kullanılır.
- Tüm sorgular parametrelidir. Zaman damgaları UTC epoch saniyesidir (tam sayı).
- Şema sürümü `PRAGMA user_version` ile tutulur; bilinmeyen (daha yeni) sürüm açılmaz.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE mails (
    id          INTEGER PRIMARY KEY,
    dedupe_key  TEXT NOT NULL UNIQUE,
    received_at INTEGER NOT NULL,
    status      TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    not_before  INTEGER NOT NULL DEFAULT 0,
    lease_until INTEGER NOT NULL DEFAULT 0,
    updated_at  INTEGER NOT NULL,
    email_json  TEXT,
    outcome     TEXT NOT NULL DEFAULT '',
    last_error  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX mails_pick ON mails(status, not_before, id);

CREATE TABLE events (
    id     INTEGER PRIMARY KEY,
    kind   TEXT NOT NULL,
    sender TEXT NOT NULL,
    domain TEXT NOT NULL,
    at     INTEGER NOT NULL
);
CREATE INDEX events_kind_at ON events(kind, at);
CREATE INDEX events_sender ON events(kind, sender, at);
CREATE INDEX events_domain ON events(kind, domain, at);

CREATE TABLE outbox (
    id          INTEGER PRIMARY KEY,
    mail_id     INTEGER,
    conv_key    TEXT NOT NULL DEFAULT '',
    to_addr     TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    headers     TEXT NOT NULL,
    message_id  TEXT NOT NULL,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL,
    send_at     INTEGER NOT NULL DEFAULT 0,
    reasons     TEXT NOT NULL DEFAULT '[]',
    attempts    INTEGER NOT NULL DEFAULT 0,
    last_error  TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);
CREATE INDEX outbox_due ON outbox(status, kind, send_at);

CREATE TABLE conversations (
    key        TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE requests (
    key        TEXT PRIMARY KEY,
    status     TEXT NOT NULL,
    data       TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);
CREATE INDEX requests_status ON requests(status, created_at);
"""


def epoch(moment: datetime) -> int:
    """datetime -> UTC epoch saniyesi. Saat dilimsiz değer UTC sayılmaz, hata verir."""
    if moment.tzinfo is None:
        raise ValueError("saat dilimsiz zaman kabul edilmez (UTC kullanın)")
    return int(moment.astimezone(timezone.utc).timestamp())


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    target = str(path)
    # Tek bağlantı API iş parçacıkları arasında paylaşılır. Hazır ifade önbelleği açıkken aynı SQL'i eşzamanlı çalıştıran iki istek
    # aynı ifadeyi kullanıp "bad parameter or other API misuse" verir (panel sayfası birkaç isteği birden atar); bu yüzden kapalı.
    conn = sqlite3.connect(target, isolation_level=None, check_same_thread=False, cached_statements=0)
    conn.row_factory = sqlite3.Row
    if target != ":memory:":
        conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > SCHEMA_VERSION:
        conn.close()
        raise RuntimeError(f"veritabanı daha yeni bir sürümden (v{version}); bu sürüm v{SCHEMA_VERSION} biliyor")
    if version == 0:
        conn.executescript("BEGIN IMMEDIATE;" + _SCHEMA + f"PRAGMA user_version={SCHEMA_VERSION};COMMIT;")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
