"""Katman 1: Temizlik.

Mailin müşterinin gerçekten yazdığı kısmını ayırır: alıntı geçmişi, imza ve HTML
atılır. Böylece sonraki katmanlar (maskeleme, anlama) daha az ve daha temiz metin
görür; model maliyeti düşer.

İmza silinmez, ayrı döndürülür: ad ve telefon çıkarma (kodla, modelsiz) imzaya
bakabilir.

İlke: emin değilsek kesmeyiz. Cevap başlığı yalnız tam bir kalıba uyarsa (ör.
"... yazdı:" ile biten satır) alıntı sayılır. Selamlama satırları ("Saygılarımla")
imza sayılmaz, gövdede kalır.
"""

from __future__ import annotations

import html as htmllib
import re
from dataclasses import dataclass

from .models import Email
from .prefilter import _fold

# Model maliyetini sınırlar. Bundan uzun metin kesilir ve işaretlenir.
MAX_BODY_CHARS = 4000
MAX_SIGNATURE_CHARS = 1000

_QUOTED = re.compile(r"^\s*>")
_HTML_DROP = re.compile(
    r"<(script|style|head)\b.*?</\1\s*>|<blockquote\b.*?</blockquote\s*>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_BREAK = re.compile(r"<\s*(br|/p|/div|/tr|/li|/h[1-6])\b[^>]*>", re.IGNORECASE)
_HTML_TAG = re.compile(r"<[^>]*>")
_MANY_BLANKS = re.compile(r"\n{3,}")

_ORIGINAL_MESSAGE = re.compile(
    r"^-{2,}\s*(original message|orijinal ileti|orijinal mesaj|ilk ileti)\s*-{2,}$"
)
_WROTE = re.compile(r"^(on .{5,200} wrote:|.{5,200} (yazdi|yazmis):)$")
_HEADER_START = ("from:", "gonderen:", "kimden:")
_HEADER_FOLLOW = (
    "sent:", "date:", "to:", "subject:",
    "gonderilme", "gonderildi", "tarih:", "kime:", "konu:",
)
_MOBILE_FOOTER = (
    "sent from my", "sent from mail for", "get outlook for", "outlook for ios",
    "outlook for android", "iphone'umdan gonderildi", "iphone uzerinden gonderildi",
    "cihazimdan gonderildi", "android icin outlook", "ios icin outlook",
)


@dataclass(frozen=True)
class CleanedMail:
    body: str
    signature: str = ""
    had_quote: bool = False
    truncated: bool = False


def html_to_text(html: str) -> tuple[str, bool]:
    """HTML'i düz metne çevirir. İkinci değer: alıntı bloğu (blockquote) atıldı mı."""
    had_quote = bool(re.search(r"<blockquote\b", html, re.IGNORECASE))
    text = _HTML_DROP.sub(" ", html)
    text = _HTML_BREAK.sub("\n", text)
    text = _HTML_TAG.sub("", text)
    return htmllib.unescape(text), had_quote


def _norm(line: str) -> str:
    return _fold(line.replace("\u00a0", " ")).strip()


def _marker(lines: list[str], i: int) -> tuple[str, int] | None:
    """i. satırda bir işaret varsa (tür, kapladığı satır sayısı) döndürür."""
    raw = lines[i]
    folded = _norm(raw)

    if raw.rstrip() in ("--", "-- "):
        return "signature", 1
    if any(folded.startswith(p) for p in _MOBILE_FOOTER):
        return "signature", 1

    if _ORIGINAL_MESSAGE.match(folded):
        return "reply_cut", 1

    # Outlook: ayırıcı çizgiden sonra From/Gönderen başlık bloğu
    window = [_norm(x) for x in lines[i + 1 : i + 6] if x.strip()]
    if re.fullmatch(r"_{10,}", folded) and window and window[0].startswith(_HEADER_START):
        return "reply_cut", 1
    if folded.startswith(_HEADER_START) and any(w.startswith(_HEADER_FOLLOW) for w in window[:4]):
        return "reply_cut", 1

    # "... yazdı:" / "On ... wrote:" (satır sarılmış olabilir)
    spans = [(folded, 1)]
    if i + 1 < len(lines):
        spans.append((f"{folded} {_norm(lines[i + 1])}".strip(), 2))
    for text, span in spans:
        if _WROTE.match(text):
            nxt = next((x for x in lines[i + span :] if x.strip()), "")
            # Satır satır ">" ile alıntılanmışsa yalnız başlık satırı atılır, altındaki
            # (alıntı altına yazılmış) cevap korunur. Aksi halde geri kalan alıntıdır.
            return ("reply_line" if _QUOTED.match(nxt) else "reply_cut"), span
    return None


def clean_email(email: Email) -> CleanedMail:
    had_quote = False
    if email.text.strip():
        raw = email.text
    else:
        raw, had_quote = html_to_text(email.html)

    lines = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\u00a0", " ").split("\n")
    kept: list[str] = []
    signature: list[str] = []
    i = 0
    while i < len(lines):
        if _QUOTED.match(lines[i]):
            had_quote = True
            i += 1
            continue
        found = _marker(lines, i)
        if found is None:
            kept.append(lines[i].rstrip())
            i += 1
            continue
        kind, span = found
        if kind == "signature":
            signature = [ln.rstrip() for ln in lines[i:] if not _QUOTED.match(ln)]
            break
        had_quote = True
        if kind == "reply_cut":
            break
        i += span

    body = _MANY_BLANKS.sub("\n\n", "\n".join(kept)).strip()
    sig = _MANY_BLANKS.sub("\n\n", "\n".join(signature)).strip()[:MAX_SIGNATURE_CHARS]
    truncated = len(body) > MAX_BODY_CHARS
    if truncated:
        body = body[:MAX_BODY_CHARS].rstrip()
    return CleanedMail(body=body, signature=sig, had_quote=had_quote, truncated=truncated)
