"""Firma bilgileri: müşterinin sık sorduğu genel sorular ve yöneticinin panelde yazdığı cevaplar.

Cevap metnini model yazmaz. Model yalnızca maildeki sorunun hangi hazır soruya denk geldiğini seçer
(`topics`); müşteriye giden metin yöneticinin yazdığı cevaptır, aynen.
Cevabı boş bırakılan soru modele hiç gösterilmez; yani bilmediğimiz konuda uydurma ya da yanlış cevap
çıkmaz, mail eskisi gibi insana devredilir.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from .prefilter import _fold

SETTING_KEY = "company_info"
MAX_TOPICS = 30
MAX_QUESTION = 100
MAX_ANSWER = 1500

# Panelde hazır gelen sorular (cevapları boştur). id sabittir; soru metni yöneticiye açıktır.
DEFAULTS: tuple[tuple[str, str, str], ...] = (
    ("hakkimizda", "Ne iş yapıyorsunuz, firmanız hakkında bilgi verir misiniz?", "Firmanın ne yaptığını 1-3 cümleyle anlatın."),
    ("adres", "Neredesiniz, adresiniz nedir?", "Açık adres, varsa harita bağlantısı ve yol tarifi."),
    ("saatler", "Çalışma saatleriniz nedir?", "Hafta içi, hafta sonu, resmî tatil durumu."),
    ("iletisim", "Size telefonla ya da başka bir yolla nasıl ulaşabilirim?", "Telefon, WhatsApp, e-posta."),
    ("kargo", "Kargo ve teslimat nasıl yapılıyor?", "Hangi firma, kaç günde, ücret, elden teslim."),
    ("iade", "İade ve değişim koşullarınız nelerdir?", "Süre, koşullar, kimin karşıladığı."),
    ("odeme", "Hangi ödeme yöntemlerini kabul ediyorsunuz?", "Nakit, havale/EFT, kart, taksit, fatura bilgisi."),
)


@dataclass(frozen=True)
class InfoTopic:
    id: str
    question: str
    answer: str = ""
    custom: bool = False  # yönetici sonradan ekledi (hazır liste dışı)


class InfoError(ValueError):
    pass


def _slug(text: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", _fold(text)).strip("_")[:24] or "konu"
    candidate, n = base, 2
    while candidate in taken:
        candidate, n = f"{base}_{n}", n + 1
    return candidate


def hints() -> dict[str, str]:
    return {i: h for i, _, h in DEFAULTS}


def validate(raw: list[dict]) -> list[InfoTopic]:
    """Panelden gelen listeyi doğrular; kimliği olmayan yeni soruya kimlik verir."""
    if not isinstance(raw, list) or len(raw) > MAX_TOPICS:
        raise InfoError(f"en fazla {MAX_TOPICS} soru olabilir")
    builtin = {i for i, _, _ in DEFAULTS}
    out: list[InfoTopic] = []
    taken: set[str] = set()
    for row in raw:
        question = str(row.get("question", "")).strip()
        answer = str(row.get("answer", "")).strip()
        tid = str(row.get("id", "")).strip()
        if not question or len(question) > MAX_QUESTION:
            raise InfoError(f"soru 1-{MAX_QUESTION} karakter olmalı")
        if len(answer) > MAX_ANSWER:
            raise InfoError(f"cevap en fazla {MAX_ANSWER} karakter olabilir: {question[:40]}")
        if any(ord(c) < 32 and c not in "\n\t" for c in question + answer):
            raise InfoError("metinde geçersiz karakter var")
        if "\n" in question:
            raise InfoError("soru tek satır olmalı")
        if not tid:
            tid = _slug(question, taken | builtin)
        if not re.fullmatch(r"[a-z0-9_]{1,30}", tid) or tid in taken:
            raise InfoError(f"geçersiz ya da yinelenen soru kimliği: {tid!r}")
        taken.add(tid)
        out.append(InfoTopic(tid, question, answer, custom=tid not in builtin))
    return out


def defaults() -> list[InfoTopic]:
    return [InfoTopic(i, q) for i, q, _ in DEFAULTS]


def load(raw_json: str) -> list[InfoTopic]:
    """Kayıtlı liste; hiç kayıt yoksa hazır sorular (cevapsız). Hazır olup silinmiş soru geri eklenmez."""
    if not raw_json:
        return defaults()
    try:
        return validate(json.loads(raw_json))
    except (ValueError, TypeError):
        return defaults()


def dump(topics: list[InfoTopic]) -> str:
    return json.dumps([{"id": t.id, "question": t.question, "answer": t.answer} for t in topics], ensure_ascii=False)


def answerable(topics: list[InfoTopic]) -> dict[str, InfoTopic]:
    """Cevabı yazılmış sorular: modele yalnız bunlar gösterilir."""
    return {t.id: t for t in topics if t.answer.strip()}
