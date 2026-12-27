"""IMAP/SMTP bağlayıcısı (11.1): gerçek bir mail kutusundan alır, aynı kutudan cevap gönderir.

Çekirdek bu dosyayı bilmez; yalnız `MailSource` ve `MailSender` arayüzlerini kullanır (mail_io.py).

Güvenlik ve dayanıklılık kararları:
- **Yalnız şifreli bağlantı:** IMAP yalnız TLS (993), SMTP 465'te TLS, diğer portlarda STARTTLS zorunlu; sertifika doğrulanır.
  Düz metin bağlantı kurulmaz.
- **Parola** bu dosyada tutulmaz: `MailboxConfig.password` çağıran taraftan gelir (panelde şifreli depodan), `repr`e girmez.
- **Her çağrıda yeni bağlantı:** uzun ömürlü bağlantı kopmaları ve eski oturum sorunları yok; tur sayısı düşük bir sistem için yeterli.
- **En az bir kez teslim:** alınan mailler bir sonraki turun başında okundu işaretlenir; arada süreç ölürse aynı mail yine gelir ve
  kuyruktaki `Message-ID` tekrar koruması onu eler. Mail kaybolmaz.
- **Kendi mailini işlememe:** gönderen kutunun kendi adresiyse (giden kutusundan veya kendine yazılandan) atlanır.
- **Büyük mail:** boyut sınırını aşan mailin yalnız başlıkları alınır ve "büyük ek" olarak işaretlenir; çekirdek ek kuralıyla devir yapar.
- **Güvenilir başlık:** aynı adlı birden çok başlıktan en üstteki (kendi sunucunuzun eklediği) alınır; göndericinin kendi
  yazdığı sahte `Authentication-Results` altta kalır.
- Hata metinleri parola ve sunucu cevabının ham içeriğini taşımaz.
"""

from __future__ import annotations

import hashlib
import imaplib
import ipaddress
import re
import smtplib
import socket
import ssl
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import formatdate, getaddresses, parseaddr
from typing import Callable

from .mail_io import MailSendError, OutgoingMail
from . import attachments
from .models import Attachment, Email
from .oauth import OAuthError
from .reply import normalize_message_id

MAX_RAW_BYTES = 5 * 1024 * 1024
DEFAULT_TIMEOUT = 30.0
_SIZE = re.compile(rb"RFC822\.SIZE\s+(\d+)")
_UID = re.compile(rb"UID\s+(\d+)")
_INTERNALDATE = re.compile(rb'INTERNALDATE "\s*(\d{1,2})-([A-Za-z]{3})-(\d{4}) (\d\d):(\d\d):(\d\d) ([+-]\d{4})"')
_CONTROLLED_HEADERS = {"to", "from", "subject", "message-id", "date", "mime-version", "content-type",
                       "content-transfer-encoding", "cc", "bcc"}


class MailboxError(Exception):
    """Kutuya bağlanılamadı veya oturum açılamadı. `retryable`: geçici (ağ) mi, kalıcı (yanlış parola) mı."""

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass(frozen=True)
class MailboxConfig:
    imap_host: str
    smtp_host: str
    username: str
    password: str = field(repr=False)
    from_address: str = ""
    imap_port: int = 993
    smtp_port: int = 465
    folder: str = "INBOX"
    from_name: str = ""
    # Deneme süzgeci: doluysa yalnız bu adreslerden gelen okunmamış mailler alınır; kutudaki diğer maillere dokunulmaz.
    only_from: tuple[str, ...] = ()
    # Deneme süzgeci: doluysa kutuya bu andan önce düşen mailler atlanır (okundu da yapılmaz).
    not_before: datetime | None = None
    # OAuth (XOAUTH2): doluysa parola yerine her oturumda bu çağrıdan taze erişim jetonu alınır
    token_provider: Callable[[], str] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name in ("imap_host", "smtp_host"):
            validate_host(getattr(self, name))
        if not self.username.strip() or not (self.password or self.token_provider):
            raise ValueError("kullanıcı adı ve parola gerekli")
        for port in (self.imap_port, self.smtp_port):
            if not 1 <= port <= 65535:
                raise ValueError("port 1-65535 olmalı")
        if "@" not in self.sender_address or re.search(r"[\r\n<>,;\s]", self.sender_address):
            raise ValueError("gönderen adresi geçersiz")
        if self.not_before is not None and self.not_before.tzinfo is None:
            raise ValueError("not_before saat dilimi içermeli")
        for addr in self.only_from:
            if not re.fullmatch(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", addr):
                raise ValueError(f"deneme süzgecindeki adres geçersiz: {addr!r}")
        if re.search(r"[\r\n]", self.from_name + self.folder):
            raise ValueError("ad veya klasör satır sonu içeremez")

    @property
    def sender_address(self) -> str:
        return (self.from_address or self.username).strip()


def validate_host(host: str) -> str:
    """Sunucu adı: harf/rakam/tire/nokta. Kendi makinesi ve bulut meta veri adresleri reddedilir (iç ağ yoklamasına karşı);
    şirket içi özel ağ adresleri (Exchange vb.) meşru olduğu için kabul edilir."""
    host = host.strip().lower()
    if not host or len(host) > 253 or not re.fullmatch(r"[a-z0-9]([a-z0-9.-]*[a-z0-9])?", host):
        raise ValueError(f"geçersiz sunucu adı: {host!r}")
    if host == "localhost" or host.endswith(".localhost"):
        raise ValueError("yerel makineye bağlanılamaz")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_reserved or ip.is_multicast:
        raise ValueError("bu adrese bağlanılamaz")
    return host


def _imap_login(conn, config: MailboxConfig) -> None:
    if config.token_provider is not None:
        from .oauth import xoauth2_string

        blob = xoauth2_string(config.username, config.token_provider())
        conn.authenticate("XOAUTH2", lambda _challenge: blob)
    else:
        conn.login(config.username, config.password)


def _smtp_login(conn, config: MailboxConfig) -> None:
    if config.token_provider is not None:
        from .oauth import xoauth2_string

        blob = xoauth2_string(config.username, config.token_provider())
        conn.auth("XOAUTH2", lambda challenge=None: blob.decode("utf-8"), initial_response_ok=True)
    else:
        conn.login(config.username, config.password)


# ---------------------------------------------------------------------------
# Ayrıştırma
# ---------------------------------------------------------------------------

def _first_headers(msg: Message) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in msg.items():
        out.setdefault(key, " ".join(str(value).split()))  # en üstteki değer; katlanmış satırlar tek satır
    return out


def _attachments(msg: Message) -> list[Attachment]:
    found: list[Attachment] = []
    taken = stored = 0
    for part in msg.walk():
        if part.is_multipart():
            continue
        disposition = (part.get_content_disposition() or "").lower()
        filename = part.get_filename() or ""
        ctype = part.get_content_type()
        if disposition == "attachment" or filename or ctype == "message/rfc822":
            payload = part.get_payload(decode=True) or b""
            att = Attachment(filename=filename, content_type=ctype, size=len(payload), inline=disposition == "inline")
            if disposition != "inline" and attachments.storable(att, taken, stored):  # yalnız okunabilir türler, sınırlar içinde
                att.data = attachments.encode(payload)
                taken, stored = taken + att.size, stored + 1
            found.append(att)
    return found


def parse_message(raw: bytes) -> Email:
    """Ham RFC 822 baytlarından `Email` kurar. Bozuk girdide bile bir `Email` döner (güvenilmeyen girdi)."""
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    name, address = parseaddr(str(msg.get("From", "")))
    recipients = [a for _, a in getaddresses([str(v) for v in msg.get_all("To", []) + msg.get_all("Cc", [])]) if a]
    message_id = normalize_message_id(str(msg.get("Message-ID", ""))) or f"<noid-{hashlib.sha256(raw).hexdigest()[:32]}@local>"
    text = html = ""
    try:
        body = msg.get_body(preferencelist=("plain",))
        text = body.get_content() if body else ""
        body = msg.get_body(preferencelist=("html",))
        html = body.get_content() if body else ""
    except (LookupError, ValueError, KeyError):  # bilinmeyen karakter kümesi vb.
        text = text or ""
    attachments = [a for a in _attachments(msg) if a.filename or a.content_type == "message/rfc822" or not a.inline]
    return Email(message_id=message_id, sender=address.strip().lower(), sender_name=name.strip(), recipients=recipients,
                 subject=" ".join(str(msg.get("Subject", "")).split()), headers=_first_headers(msg),
                 text=text, html=html, attachments=attachments)


def parse_headers_only(raw_headers: bytes, size: int) -> Email:
    """Boyut sınırını aşan mail: yalnız başlıklar; çekirdeğin ek kuralı onu devire düşürür."""
    email = parse_message(raw_headers)
    email.attachments = [Attachment(filename="(büyük mail)", content_type="application/octet-stream", size=size)]
    return email


# ---------------------------------------------------------------------------
# IMAP
# ---------------------------------------------------------------------------

ImapFactory = Callable[[str, int, float], "imaplib.IMAP4"]


def _default_imap(host: str, port: int, timeout: float) -> imaplib.IMAP4:
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)


def _imap_error(exc: Exception) -> MailboxError:
    if isinstance(exc, imaplib.IMAP4.error):
        return MailboxError("IMAP oturumu açılamadı: kullanıcı adı/parola veya yetki hatalı", retryable=False)
    if isinstance(exc, ssl.SSLError):
        return MailboxError("IMAP TLS hatası: sertifika doğrulanamadı", retryable=False)
    return MailboxError(f"IMAP bağlantı hatası ({type(exc).__name__})", retryable=True)


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _imap_date(day: date) -> str:
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


def _search_criteria(only_from: tuple[str, ...], not_before: datetime | None = None) -> tuple[str, ...]:
    """IMAP SEARCH ölçütü: okunmamış; deneme süzgeci varsa yalnız o gönderenler (sunucu tarafında, diğer maile dokunulmaz).
    Birden çok gönderen öneki OR ile birleşir: OR FROM "a" OR FROM "b" FROM "c"."""
    since: tuple[str, ...] = ()
    if not_before is not None:  # IMAP SINCE yalnız tarih bilir (sunucu saat dilimi belirsiz): bir gün önce, kesin saat sonra denetlenir
        since = ("SINCE", _imap_date((not_before - timedelta(days=1)).date()))
    if not only_from:
        return ("UNSEEN", *since)
    tokens: list[str] = []
    for addr in only_from[:-1]:
        tokens += ["OR", "FROM", f'"{addr}"']
    tokens += ["FROM", f'"{only_from[-1]}"']
    return ("UNSEEN", *since, *tokens)


class ImapSource:
    """`MailSource` uygulaması: okunmamış mailleri alır, bir sonraki turda okundu işaretler."""

    def __init__(self, config: MailboxConfig, factory: ImapFactory = _default_imap, *,
                 max_raw_bytes: int = MAX_RAW_BYTES, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.config, self.factory, self.max_raw, self.timeout = config, factory, max_raw_bytes, timeout
        self._unacked: list[bytes] = []
        self.skipped_own = 0

    def _open(self) -> imaplib.IMAP4:
        try:
            conn = self.factory(self.config.imap_host, self.config.imap_port, self.timeout)
            _imap_login(conn, self.config)
            typ, _ = conn.select(self.config.folder)
            if typ != "OK":
                raise MailboxError("IMAP klasörü açılamadı", retryable=False)
            return conn
        except MailboxError:
            raise
        except OAuthError as exc:
            raise MailboxError(f"OAuth jetonu alınamadı: {exc}", retryable=not exc.permanent) from None
        except (imaplib.IMAP4.error, OSError, ssl.SSLError, socket.timeout) as exc:
            raise _imap_error(exc) from None

    def _mark_seen(self, conn: imaplib.IMAP4, uids: list[bytes]) -> None:
        for uid in uids:
            conn.uid("STORE", uid, "+FLAGS", "(\\Seen)")

    def fetch(self, limit: int = 50) -> list[Email]:
        if limit < 1:
            raise ValueError("limit en az 1 olmalı")
        conn = self._open()
        try:
            self._mark_seen(conn, self._unacked)
            self._unacked = []
            typ, data = conn.uid("SEARCH", None, *_search_criteria(self.config.only_from, self.config.not_before))
            uids = data[0].split()[:limit] if typ == "OK" and data and data[0] else []
            emails: list[Email] = []
            own = self.config.sender_address.lower()
            for uid in uids:
                if not self._arrived_after(conn, uid):
                    continue  # süzgeç öncesi mail: ne alınır ne okundu yapılır
                email = self._fetch_one(conn, uid)
                self._unacked.append(uid)  # başarılı veya atlanan; bir sonraki turda okundu olur
                if email is None:
                    continue
                if email.sender in {own, self.config.username.strip().lower()}:
                    self.skipped_own += 1
                    continue
                emails.append(email)
            return emails
        except (imaplib.IMAP4.error, OSError, ssl.SSLError, socket.timeout) as exc:
            raise _imap_error(exc) from None
        finally:
            try:
                conn.logout()
            except Exception:  # noqa: BLE001 - kapanış hatası sonucu değiştirmez
                pass

    def _arrived_after(self, conn: imaplib.IMAP4, uid: bytes) -> bool:
        """Deneme süzgeci `not_before`: mailin kutuya düştüğü an (INTERNALDATE) bu andan sonra mı? Süzgeç yoksa hep evet."""
        if self.config.not_before is None:
            return True
        typ, data = conn.uid("FETCH", uid, "(INTERNALDATE)")
        raw = b" ".join(d for d in (data or []) if isinstance(d, bytes))
        match = _INTERNALDATE.search(raw) if typ == "OK" else None
        if match is None or match.group(2).decode().title() not in _MONTHS:
            return False  # saatini bilemediğimiz maili işlemeyiz
        day, mon, year, hh, mm, ss, zone = (g.decode() for g in match.groups())
        offset = timedelta(hours=int(zone[:3]), minutes=int(zone[0] + zone[3:5]))
        arrived = datetime(int(year), _MONTHS.index(mon.title()) + 1, int(day), int(hh), int(mm), int(ss),
                           tzinfo=timezone(offset))
        return arrived >= self.config.not_before

    def _fetch_one(self, conn: imaplib.IMAP4, uid: bytes) -> Email | None:
        typ, data = conn.uid("FETCH", uid, "(RFC822.SIZE)")
        match = _SIZE.search(b" ".join(d for d in (data or []) if isinstance(d, bytes))) if typ == "OK" else None
        size = int(match.group(1)) if match else 0
        part = "BODY.PEEK[HEADER]" if size > self.max_raw else "BODY.PEEK[]"
        typ, data = conn.uid("FETCH", uid, f"({part})")
        raw = next((d[1] for d in (data or []) if isinstance(d, tuple) and len(d) > 1), None)
        if typ != "OK" or not isinstance(raw, bytes):
            return None
        return parse_headers_only(raw, size) if size > self.max_raw else parse_message(raw)


# ---------------------------------------------------------------------------
# SMTP
# ---------------------------------------------------------------------------

SmtpFactory = Callable[[str, int, float], "smtplib.SMTP"]


def _default_smtp(host: str, port: int, timeout: float) -> smtplib.SMTP:
    context = ssl.create_default_context()
    if port == 465:
        return smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
    conn = smtplib.SMTP(host, port, timeout=timeout)
    conn.ehlo()
    if not conn.has_extn("starttls"):
        conn.close()
        raise MailSendError("SMTP sunucusu STARTTLS sunmuyor; düz metin gönderim yapılmaz", retryable=False)
    conn.starttls(context=context)
    conn.ehlo()
    return conn


def _smtp_error(exc: Exception) -> MailSendError:
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return MailSendError("SMTP oturumu açılamadı: kullanıcı adı/parola hatalı", retryable=False)
    if isinstance(exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused)):
        return MailSendError("SMTP sunucusu adresi reddetti", retryable=False)
    if isinstance(exc, smtplib.SMTPResponseException):
        return MailSendError(f"SMTP hatası {exc.smtp_code}", retryable=400 <= exc.smtp_code < 500)
    if isinstance(exc, ssl.SSLError):
        return MailSendError("SMTP TLS hatası: sertifika doğrulanamadı", retryable=False)
    return MailSendError(f"SMTP bağlantı hatası ({type(exc).__name__})", retryable=True)


def build_message(mail: OutgoingMail, config: MailboxConfig) -> EmailMessage:
    msg = EmailMessage(policy=policy.SMTP)
    try:
        msg["From"] = f"{config.from_name} <{config.sender_address}>" if config.from_name else config.sender_address
        msg["To"] = mail.to
        msg["Subject"] = mail.subject
        msg["Message-ID"] = mail.message_id
        msg["Date"] = formatdate(localtime=False)
        for key, value in mail.headers.items():
            if key.lower() not in _CONTROLLED_HEADERS:
                msg[key] = value
        msg.set_content(mail.body, charset="utf-8")
    except (ValueError, TypeError) as exc:  # satır sonu içeren başlık vb. (başlık enjeksiyonu)
        raise MailSendError(f"mail kurulamadı: {type(exc).__name__}", retryable=False) from None
    return msg


class SmtpSender:
    """`MailSender` uygulaması."""

    def __init__(self, config: MailboxConfig, factory: SmtpFactory = _default_smtp, *, timeout: float = DEFAULT_TIMEOUT) -> None:
        self.config, self.factory, self.timeout = config, factory, timeout

    def send(self, mail: OutgoingMail) -> str:
        msg = build_message(mail, self.config)
        try:
            conn = self.factory(self.config.smtp_host, self.config.smtp_port, self.timeout)
        except MailSendError:
            raise
        except (smtplib.SMTPException, OSError, ssl.SSLError, socket.timeout) as exc:
            raise _smtp_error(exc) from None
        try:
            _smtp_login(conn, self.config)
            conn.send_message(msg, from_addr=self.config.sender_address, to_addrs=[mail.to])
        except OAuthError as exc:
            raise MailSendError(f"OAuth jetonu alınamadı: {exc}", retryable=not exc.permanent) from None
        except (smtplib.SMTPException, OSError, ssl.SSLError, socket.timeout) as exc:
            raise _smtp_error(exc) from None
        finally:
            try:
                conn.quit()
            except Exception:  # noqa: BLE001
                pass
        return mail.message_id


def check_mailbox(config: MailboxConfig, imap: ImapFactory = _default_imap, smtp: SmtpFactory = _default_smtp) -> tuple[bool, str]:
    """Panelin "Bağlantıyı dene" düğmesi: IMAP'ta oturum açıp klasörü seçer, SMTP'de oturum açar. Mail göndermez, okumaz."""
    try:
        conn = imap(config.imap_host, config.imap_port, DEFAULT_TIMEOUT)
        try:
            _imap_login(conn, config)
            typ, _ = conn.select(config.folder, readonly=True)
            if typ != "OK":
                return False, "IMAP klasörü açılamadı"
        finally:
            try:
                conn.logout()
            except Exception:  # noqa: BLE001
                pass
    except OAuthError as exc:
        return False, f"OAuth jetonu alınamadı: {exc}"
    except (imaplib.IMAP4.error, OSError, ssl.SSLError, socket.timeout) as exc:
        return False, str(_imap_error(exc))
    try:
        conn = smtp(config.smtp_host, config.smtp_port, DEFAULT_TIMEOUT)
        try:
            _smtp_login(conn, config)
            conn.noop()
        finally:
            try:
                conn.quit()
            except Exception:  # noqa: BLE001
                pass
    except MailSendError as exc:
        return False, str(exc)
    except OAuthError as exc:
        return False, f"OAuth jetonu alınamadı: {exc}"
    except (smtplib.SMTPException, OSError, ssl.SSLError, socket.timeout) as exc:
        return False, str(_smtp_error(exc))
    return True, "IMAP ve SMTP bağlantısı çalışıyor."
