"""Protokol düzeyinde IMAP/SMTP testi: gerçek soket, gerçek TLS, bağımsız (üçüncü taraf) sunucularla.

Neyi sınar: `ImapSource` (oturum, UNSEEN + OR FROM + SINCE araması, INTERNALDATE, okundu işaretleme), `SmtpSender` (implicit TLS, AUTH,
başlıklar, zarf alıcısı), yanlış parola ve güvenilmeyen sertifika davranışı, `only_from` (yalnız belirli gönderenleri alma) süzgeci.
Neyi SINAMAZ: Gmail/Outlook/Dovecot gibi gerçek sağlayıcıların ayrıntıları, OAuth, STARTTLS, çok büyük kutular.

Gereksinim (yalnız bu test için, depoya bağımlılık eklemez): ayrı bir sanal ortamda `pip install pymap aiosmtpd` ve `openssl`.
Kullanım:  python scripts/protokol_testi.py <pymap_aiosmtpd_python_yolu>     (ör. /tmp/sv/bin/python)
Sunucular yalnız 127.0.0.1'e açılır ve test bitince kendi süreç kimlikleriyle kapatılır."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SMTP_SERVER = r'''
import asyncio, ssl, sys, pathlib, itertools
from aiosmtpd.controller import Controller
from aiosmtpd.smtp import AuthResult, LoginPassword
OUT = pathlib.Path(sys.argv[2]); OUT.mkdir(exist_ok=True)
n = itertools.count(1)
def auth(server, session, envelope, mechanism, auth_data):
    if isinstance(auth_data, LoginPassword) and auth_data.login == b"test@firma.com" and auth_data.password == b"pw":
        return AuthResult(success=True)
    return AuthResult(success=False, handled=False)
class H:
    async def handle_DATA(self, server, session, envelope):
        (OUT / f"{next(n):03d}.eml").write_bytes(envelope.original_content)
        (OUT / f"{n.__reduce__()[1][0]-1:03d}.rcpt").write_text(f"{envelope.mail_from}\n" + "\n".join(envelope.rcpt_tos))
        return "250 OK"
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain("c.pem", "k.pem")
c = Controller(H(), hostname="127.0.0.1", port=int(sys.argv[1]), ssl_context=ctx, authenticator=auth, auth_required=True, auth_require_tls=False)
c.start(); print("hazir", flush=True)
try:
    asyncio.get_event_loop().run_forever()
except KeyboardInterrupt:
    pass

'''
TLS_PROXY = r'''
import asyncio, ssl, sys
LISTEN, TARGET = int(sys.argv[1]), int(sys.argv[2])
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain("c.pem", "k.pem")
async def pipe(r, w):
    try:
        while data := await r.read(65536):
            w.write(data); await w.drain()
    except Exception:
        pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(cr, cw):
    try:
        tr, tw = await asyncio.open_connection("127.0.0.1", TARGET)
    except Exception:
        cw.close(); return
    await asyncio.gather(pipe(cr, tw), pipe(tr, cw))
async def main():
    srv = await asyncio.start_server(handle, "127.0.0.1", LISTEN, ssl=ctx)
    print("hazir", flush=True)
    async with srv: await srv.serve_forever()
asyncio.run(main())

'''
TEST = r'''
import imaplib, smtplib, ssl, sys, time, pathlib
from datetime import datetime, timezone, timedelta
from email.message import EmailMessage
from posta.mailbox import ImapSource, SmtpSender, MailboxConfig, MailboxError, check_mailbox
from posta.mail_io import OutgoingMail, MailSendError
D = pathlib.Path(sys.argv[1])
CTX = ssl.create_default_context(cafile=str(D / "c.pem"))
IMAP_PORT, SMTP_PORT = 14993, 14465
imap_f = lambda host, port, timeout: imaplib.IMAP4_SSL("127.0.0.1", port, ssl_context=CTX, timeout=timeout)
smtp_f = lambda host, port, timeout: smtplib.SMTP_SSL("127.0.0.1", port, timeout=timeout, context=CTX)
def cfg(**kw):
    base = dict(imap_host="mail.firma.test", smtp_host="mail.firma.test", username="test@firma.com", password="pw",
                imap_port=IMAP_PORT, smtp_port=SMTP_PORT)
    base.update(kw); return MailboxConfig(**base)
def mail(frm, subject, body="3 mm 16 mm paslanmaz vida var mı?"):
    m = EmailMessage(); m["From"] = frm; m["To"] = "test@firma.com"; m["Subject"] = subject
    m["Message-ID"] = f"<{subject.replace(' ','')}@x.test>"; m.set_content(body); return m.as_bytes()
results = []
def check(name, ok, detail=""):
    results.append(ok); print(("GEÇTİ " if ok else "KALDI ") + name + (f"  [{detail}]" if detail else ""))
# --- tohumlama (IMAP APPEND ile, gerçek protokol)
seed = imaplib.IMAP4_SSL("127.0.0.1", IMAP_PORT, ssl_context=CTX)
seed.login("test@firma.com", "pw")
now = datetime.now(timezone.utc)
old = now - timedelta(days=3)
for frm, sub, when in [("Ali <ali@izinli.com>", "izinli bir", now), ("Veli <veli@izinli2.com>", "izinli iki", now),
                       ("Spam <x@baska.com>", "baska bir", now), ("Zeynep <z@baska2.com>", "baska iki", now),
                       ("Ali <ali@izinli.com>", "izinli ESKI", old)]:
    typ, _ = seed.append("INBOX", None, imaplib.Time2Internaldate(when.timestamp()), mail(frm, sub))
    assert typ == "OK"
seed.logout()
# 1) bağlantı denemesi + yanlış parola
ok, msg = check_mailbox(cfg(), imap_f, smtp_f); check("bağlantıyı dene (doğru parola)", ok, msg)
ok, msg = check_mailbox(cfg(password="yanlis"), imap_f, smtp_f); check("yanlış parola reddedilir", not ok, msg)
try:
    ImapSource(cfg(password="yanlis"), imap_f).fetch(); check("yanlış parolada fetch hata verir", False)
except MailboxError as e:
    check("yanlış parolada fetch hata verir (yeniden denenmez)", e.retryable is False, str(e))
# 2) yalnız belirli gönderenler (only_from, OR) + not_before
src = ImapSource(cfg(only_from=("ali@izinli.com", "veli@izinli2.com"), not_before=now - timedelta(hours=1)), imap_f)
got = src.fetch()
subs = sorted(e.subject for e in got)
check("yalnız izinli gönderenler alındı (OR araması)", subs == ["izinli bir", "izinli iki"], str(subs))
# diğer maillere dokunulmadı mı? (ikinci turda okundu işaretlenir, ama başkaları hâlâ UNSEEN olmalı)
src.fetch()  # ilk turdakileri okundu işaretler
chk = imaplib.IMAP4_SSL("127.0.0.1", IMAP_PORT, ssl_context=CTX); chk.login("test@firma.com", "pw"); chk.select("INBOX")
_, d = chk.uid("SEARCH", None, "UNSEEN"); unseen = len(d[0].split())
_, d = chk.uid("SEARCH", None, "SEEN"); seen = len(d[0].split())
chk.logout()
check("izinli olmayanlar ve eski mail okunmadı kaldı (3 UNSEEN, 2 SEEN)", (unseen, seen) == (3, 2), f"unseen={unseen} seen={seen}")
again = ImapSource(cfg(only_from=("ali@izinli.com", "veli@izinli2.com"), not_before=now - timedelta(hours=1)), imap_f).fetch()
check("ikinci turda aynı mail tekrar gelmiyor", again == [], str([e.subject for e in again]))
# 3) süzgeçsiz tur: kalan 3 okunmamış gelir
rest = ImapSource(cfg(), imap_f).fetch()
check("süzgeç kapalıyken kalan okunmamışlar gelir", sorted(e.subject for e in rest) == ["baska bir", "baska iki", "izinli ESKI"], str(sorted(e.subject for e in rest)))
# 4) SMTP gönderim
sender = SmtpSender(cfg(from_name="Test Firma"), smtp_f)
out = OutgoingMail(to="ali@izinli.com", subject="Re: izinli bir", body="Merhaba, stokta var.", headers={"In-Reply-To": "<izinlibir@x.test>", "Auto-Submitted": "auto-replied"}, message_id="<yanit1@firma.com>")
mid = sender.send(out); time.sleep(0.5)
files = sorted((D / "giden").glob("*.eml"))
raw = files[-1].read_text(errors="replace") if files else ""
check("SMTP ile cevap gönderildi", mid == "<yanit1@firma.com>" and "Merhaba, stokta var." in raw, str(len(files)))
check("başlıklar doğru (In-Reply-To, Auto-Submitted, From adı)", all(s in raw for s in ["In-Reply-To: <izinlibir@x.test>", "Auto-Submitted: auto-replied", "Test Firma"]))
rcpt = (D / "giden" / (files[-1].stem + ".rcpt")).read_text().split("\n") if files else []
check("zarf alıcısı yalnız müşteri", rcpt[1:] == ["ali@izinli.com"], str(rcpt))
try:
    SmtpSender(cfg(password="yanlis"), smtp_f).send(out); check("SMTP yanlış parola reddedilir", False)
except MailSendError as e:
    check("SMTP yanlış parola reddedilir (yeniden denenmez)", e.retryable is False, str(e))
# 5) TLS doğrulama: sertifikaya güvenmeyen varsayılan bağlam bağlanmamalı
bad = lambda h, p, t: imaplib.IMAP4_SSL("127.0.0.1", p, ssl_context=ssl.create_default_context(), timeout=t)
try:
    ImapSource(cfg(), bad).fetch(); check("güvenilmeyen sertifikada IMAP reddedilir", False)
except MailboxError as e:
    check("güvenilmeyen sertifikada IMAP reddedilir", "sertifika" in str(e), str(e))
print(f"\n{sum(results)}/{len(results)} geçti"); sys.exit(0 if all(results) else 1)

'''


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    server_python = Path(sys.argv[1])
    pymap = server_python.parent / "pymap"
    work = Path(tempfile.mkdtemp(prefix="posta-protokol-"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "k.pem", "-out", "c.pem", "-days", "2",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1"], cwd=work, check=True, capture_output=True)
    (work / "smtp_server.py").write_text(SMTP_SERVER, encoding="utf-8")
    (work / "tls_proxy.py").write_text(TLS_PROXY, encoding="utf-8")
    (work / "test.py").write_text(TEST.replace("import imaplib", f"import sys; sys.path.insert(0, {str(ROOT / 'src')!r})\nimport imaplib", 1), encoding="utf-8")
    procs = [
        subprocess.Popen([str(pymap), "--host", "127.0.0.1", "--port", "14143", "--no-tls", "dict", "--demo-user", "test@firma.com",
                          "--demo-password", "pw"], cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
        subprocess.Popen([str(server_python), "tls_proxy.py", "14993", "14143"], cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
        subprocess.Popen([str(server_python), "smtp_server.py", "14465", "giden"], cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
    ]
    try:
        time.sleep(4)
        return subprocess.run([sys.executable, "test.py", str(work)], cwd=work).returncode
    finally:
        for p in procs:      # yalnız bu betiğin başlattığı süreçler
            p.terminate()
        for p in procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    sys.exit(main())
