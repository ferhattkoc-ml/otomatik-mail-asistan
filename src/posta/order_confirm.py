"""Sipariş onayı algılama (Aşama 5): müşteri verilen teklife kısa ve açık bir onayla dönmüşse True.

Model kullanılmaz; kural tabanlıdır ve temkinlidir. Emin olunmayan her şey (soru, değişiklik isteği, "ama", olumsuzluk,
uzun metin) onay SAYILMAZ ve mail her zamanki yoldan işlenir. Onay sayılsa bile hiçbir şey kendiliğinden gönderilmez:
talep kartı "sipariş onaylandı" olur ve cevap taslak olarak insana düşer.
"""

from __future__ import annotations

import re

MAX_WORDS = 14

_POSITIVE = (
    "onayliyorum", "onayliyoruz", "onayladim", "onayladik", "onaylanmistir", "onayimiz", "onayimdir",
    "kabul ediyorum", "kabul ediyoruz", "kabul ettim", "kabul ettik", "kabul edilmistir", "kabulumuzdur", "kabulumdur",
    "siparis veriyorum", "siparis veriyoruz", "siparis verelim", "siparis verecegim", "siparis verecegiz", "siparisi veriyorum",
    "siparisi veriyoruz", "siparis olusturabilirsiniz", "siparisi olusturabilirsiniz", "siparise gecebilirsiniz", "siparisimiz",
)
_BLOCKERS = (
    "degil", "onaylamiyor", "kabul etmiyor", "kabul edemiyor", "istemiyor", "vazgec", "iptal", "hayir", "olmaz", "ama ", "fakat",
    "ancak", "lakin", "yalniz", "sadece", "eger", "olursa", "olmasi", "indirim", "iskonto", "fiyat", "pahali", "degisik", "degistir",
    "adet", "miktar", "yerine", "ekle", "cikar", "daha", "mumkun mu", "olur mu", "musait", "sonra", "dusunece", "danis", "?",
)
_TRANS = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ü": "u", "Ü": "u", "ö": "o", "Ö": "o", "ç": "c", "Ç": "c"})


def _fold(text: str) -> str:
    return re.sub(r"\s+", " ", text.translate(_TRANS).lower()).strip()


def is_order_confirmation(text: str) -> bool:
    folded = _fold(text)
    if not folded:
        return False
    words = re.findall(r"[a-z0-9]+", folded)
    if not words or len(words) > MAX_WORDS:
        return False
    padded = folded + " "
    if any(b in padded for b in _BLOCKERS):
        return False
    return any(p in folded for p in _POSITIVE)
