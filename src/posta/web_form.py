"""Web formu kanalı (Aşama 7): firmanın sitesindeki iletişim formu, mail gibi aynı çekirdekten geçer.

Çekirdek kanal bilmez: form gönderimi bir `Email`e çevrilip normal mail kuyruğuna girer; cevap, formdaki adrese mail olarak gider.
Güvenlik kararları:
- Form varsayılan KAPALIDIR; yönetici açar ve hangi site adreslerinden (Origin) gönderim kabul edileceğini yazar.
- Formda yazan adres kimse tarafından doğrulanmadığı için gönderen DOĞRULANMIŞ sayılmaz (SPF/DKIM/DMARC sonucu eklenmez):
  cevap hiçbir zaman kendiliğinden gitmez, taslak olarak insana düşer. Böylece form, başkasının adresine mail yağdırmak için kullanılamaz.
- Başlık, ek ve HTML kabul edilmez; yalnız ad, adres ve düz metin. Boyut sınırlıdır.
- Hız sınırı: aynı istemciden saatte en çok 5, formun tamamı için saatte en çok 100 gönderim. Sınır aşılınca 429 döner.
- Gizli tuzak alanı (bot) dolduysa gönderim sessizce kabul edilmiş gibi yanıtlanır ve atılır.
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import uuid
from datetime import datetime
from urllib.parse import urlsplit

from .db import epoch, transaction
from .models import Email

CHANNEL_HEADER = "X-Posta-Kanal"
CHANNEL = "web-formu"
PER_CLIENT = 5
PER_HOUR = 100
WINDOW = 3600
MAX_ORIGINS = 20
MIN_MESSAGE = 5
MAX_MESSAGE = 5000

_EMAIL = re.compile(r"^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)+$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

SCHEMA = """
CREATE TABLE IF NOT EXISTS web_form_event (
    client TEXT NOT NULL,
    at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_web_form_event_at ON web_form_event(at);
"""


class FormError(ValueError):
    """Gönderim geçersiz; mesaj ziyaretçiye gösterilir."""


def normalize_origin(value: str) -> str:
    """`https://site.com` biçimine indirger (yol, sorgu ve sondaki eğik çizgi atılır); geçersizse FormError."""
    raw = value.strip().lower()
    if raw == "*":
        raise FormError("her siteye izin verilemez; site adresini tek tek yazın")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.username or parts.password or " " in raw:
        raise FormError(f"geçersiz site adresi: {value.strip()[:60]!r} (https://site.com biçiminde yazın)")
    return f"{parts.scheme}://{parts.netloc}"


def normalize_origins(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values:
        if not v.strip():
            continue
        o = normalize_origin(v)
        if o not in out:
            out.append(o)
    if len(out) > MAX_ORIGINS:
        raise FormError(f"en çok {MAX_ORIGINS} site adresi tanımlanabilir")
    return out


def clean_text(value: str) -> str:
    return _CONTROL.sub("", value).replace("\r\n", "\n").replace("\r", "\n").strip()


def build_email(name: str, address: str, message: str) -> Email:
    name, address, message = clean_text(name)[:100], address.strip(), clean_text(message)
    name = " ".join(name.split())
    if not _EMAIL.match(address) or len(address) > 200:
        raise FormError("geçerli bir e-posta adresi yazın")
    if len(message) < MIN_MESSAGE:
        raise FormError("mesajınızı yazın")
    if len(message) > MAX_MESSAGE:
        raise FormError(f"mesaj en çok {MAX_MESSAGE} karakter olabilir")
    return Email(message_id=f"<web-{uuid.uuid4().hex}@web-formu.invalid>", sender=address.lower(), sender_name=name, subject="Web formu",
                 text=message, headers={CHANNEL_HEADER: CHANNEL})


class FormGuard:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        conn.executescript(SCHEMA)

    @staticmethod
    def _client(ip: str) -> str:
        return hashlib.sha256(("web-form:" + ip).encode()).hexdigest()[:24]  # ham adres saklanmaz

    def allow(self, ip: str, now: datetime) -> bool:
        """Gönderimi sayar ve sınır aşıldıysa False döner. Reddedilen de sayılır."""
        t, client = epoch(now), self._client(ip)
        with transaction(self.conn) as c:
            c.execute("DELETE FROM web_form_event WHERE at<?", (t - 86400,))
            mine = c.execute("SELECT COUNT(*) FROM web_form_event WHERE client=? AND at>?", (client, t - WINDOW)).fetchone()[0]
            total = c.execute("SELECT COUNT(*) FROM web_form_event WHERE at>?", (t - WINDOW,)).fetchone()[0]
            c.execute("INSERT INTO web_form_event(client, at) VALUES (?,?)", (client, t))
        return mine < PER_CLIENT and total < PER_HOUR
