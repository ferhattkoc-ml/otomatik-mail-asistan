"""Katman 4: Cevap şablonları.

Cevabın her cümlesi YAML dosyasındaki bir şablondan gelir. Şablonlar yer tutucu
beyaz listesine bağlıdır: bir şablon yalnız kendi tanımlı yer tutucularını ve
HEPSİNİ kullanabilir. Böylece
- şablon yazarı bir bilgiyi (kod, adet, fiyat) yanlışlıkla düşüremez,
- tanımsız bir yer tutucu sessizce boş kalmaz, yükleme hatası olur,
- işlemede eksik veya fazla değer verilirse hata fırlar (boş/yarım cevap gitmez).

Değerler tek geçişte yerleştirilir (özyineleme yok): müşteriden gelen bir değerin
içindeki "{kod}" gibi metin yeniden yorumlanmaz. Değerlerdeki satır sonu ve denetim
karakterleri temizlenir.

Her şablonun içeriği Türkçedir; yeni dil dosyası eklemek kodu değiştirmez.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Mapping

import yaml

# Şablon anahtarı -> kullanılması ZORUNLU ve izinli tek yer tutucu kümesi.
TEMPLATE_SPECS: dict[str, frozenset[str]] = {
    "selam_adli": frozenset({"ad"}),
    "selam_adsiz": frozenset(),
    "kapanis": frozenset({"firma_adi"}),
    "kalem_baslik": frozenset({"sira", "aciklama"}),
    "aciklama_yok": frozenset(),
    "kalem_kayitli": frozenset({"aciklama", "kod"}),
    "kalem_stokta": frozenset({"aciklama", "kod"}),
    "kalem_stok_yeterli": frozenset({"aciklama", "kod", "miktar"}),
    "kalem_stok_yetersiz": frozenset({"aciklama", "kod", "miktar", "stok"}),
    "kalem_stok_yok": frozenset({"aciklama", "kod"}),
    "kalem_stok_az": frozenset({"aciklama", "kod"}),
    "kalem_stok_yetersiz_bant": frozenset({"aciklama", "kod", "miktar"}),
    "stok_teyit": frozenset({"aciklama", "kod"}),
    "fiyat": frozenset({"fiyat"}),
    "toplam": frozenset({"miktar", "toplam"}),
    "genel_toplam": frozenset({"toplam"}),
    "kalem_bulunamadi": frozenset({"aciklama"}),
    "kalem_uzmana": frozenset({"aciklama"}),
    "fiyat_uzmana": frozenset({"aciklama"}),
    "bilgi_uzmana": frozenset({"aciklama"}),
    "uzmana_yonlendir": frozenset(),
    "yakin_secenekler_baslik": frozenset(),
    "yakin_secenek": frozenset({"aciklama", "kod"}),
    "soru": frozenset({"soru"}),
    "soru_secenekli": frozenset({"soru", "secenekler"}),
    "iletisim_iste": frozenset({"eksik"}),
    "iletisim_ad": frozenset(),
    "iletisim_telefon": frozenset(),
    "ek_alindi": frozenset(),
    "devir": frozenset({"devir"}),
    "baglayici_degil": frozenset(),
    "fiyat_ozel": frozenset({"fiyat"}),
    "siparis_alindi": frozenset(),
    "teklif_ozel_fiyat": frozenset(),
    "teklif_giris": frozenset(),
    "teklif_kalem": frozenset({"sira", "aciklama", "kod", "miktar", "fiyat", "toplam"}),
    "teklif_gecerlilik": frozenset({"gun"}),
    "teklif_onay": frozenset(),
}

# Sonradan eklenen anahtarlar: eski şablon dosyalarında yoksa bu genel metinler kullanılır (dosyalar bozulmasın).
OPTIONAL_DEFAULTS: dict[str, str] = {
    "siparis_alindi": "Onayınız için teşekkür ederiz. Siparişiniz ekibimize iletildi; teslimat ve ödeme ayrıntıları için en kısa sürede size dönüş yapılacaktır.",
    "fiyat_ozel": "Size özel birim fiyat: {fiyat}.",
    "teklif_ozel_fiyat": "Bu teklifteki fiyatlar size özel tanımlı fiyatlardır.",
    "teklif_giris": "Talebiniz için hazırladığımız teklif aşağıdadır.",
    "teklif_kalem": "{sira}. {aciklama} ({kod}): {miktar} adet x {fiyat} = {toplam}",
    "teklif_gecerlilik": "Bu teklif {gun} gün geçerlidir.",
    "teklif_onay": "Siparişi onaylamak veya sorularınız için bu maile cevap yazmanız yeterlidir.",
    "kalem_stok_az": "{aciklama} ({kod}) stokumuzda sınırlı sayıda bulunuyor.",
    "kalem_stok_yetersiz_bant": "{aciklama} ({kod}) için {miktar} adetlik talebinizin tamamı şu an stokumuzdan karşılanamıyor; "
                                "uygun miktarı teyit edip size dönüş yapacağız.",
}

MAX_VALUE_CHARS = 500
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class TemplateError(ValueError):
    """Şablon dosyası geçersiz veya işleme sırasında değerler uyumsuz."""


def sanitize_value(value: object) -> str:
    """Yer tutucuya girecek değeri tek satıra indirger ve denetim karakterlerini atar."""
    text = _CONTROL.sub("", str(value))
    text = re.sub(r"\s*[\r\n]+\s*", " ", text).strip()
    return text[:MAX_VALUE_CHARS]


class Templates:
    def __init__(self, texts: Mapping[str, str], language: str = "tr") -> None:
        self.language = language
        self._texts = dict(texts)

    @property
    def keys(self) -> list[str]:
        return list(self._texts)

    def text(self, key: str) -> str:
        """Ham şablon metni (doğrulama katmanının beklenen ifadeleri çıkarması için)."""
        return self._texts[key]

    def render(self, key: str, **values: object) -> str:
        spec = TEMPLATE_SPECS.get(key)
        if spec is None:
            raise TemplateError(f"bilinmeyen şablon: {key!r}")
        given = set(values)
        if given != spec:
            missing, extra = sorted(spec - given), sorted(given - spec)
            raise TemplateError(
                f"{key}: yer tutucu değerleri uyumsuz"
                + (f", eksik: {', '.join(missing)}" if missing else "")
                + (f", fazla: {', '.join(extra)}" if extra else "")
            )
        clean = {name: sanitize_value(v) for name, v in values.items()}
        for name, value in clean.items():
            if not value:
                raise TemplateError(f"{key}: {name} değeri boş olamaz")
        return _PLACEHOLDER.sub(lambda m: clean[m.group(1)], self._texts[key])


def _validate_text(key: str, text: object) -> str:
    if not isinstance(text, str) or not text.strip():
        raise TemplateError(f"{key}: şablon metni boş veya metin değil")
    stripped = text.strip()
    used = set(_PLACEHOLDER.findall(stripped))
    allowed = TEMPLATE_SPECS[key]
    unknown = sorted(used - allowed)
    if unknown:
        raise TemplateError(f"{key}: izin verilmeyen yer tutucu: {', '.join('{'+u+'}' for u in unknown)}")
    absent = sorted(allowed - used)
    if absent:
        raise TemplateError(f"{key}: zorunlu yer tutucu eksik: {', '.join('{'+a+'}' for a in absent)}")
    leftover = _PLACEHOLDER.sub("", stripped)
    if "{" in leftover or "}" in leftover:
        raise TemplateError(f"{key}: kapanmamış veya geçersiz süslü parantez")
    return stripped


def load_templates(path: str | Path) -> Templates:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise TemplateError(f"şablon dosyası okunamadı: {path}: {exc.strerror}") from exc
    except yaml.YAMLError as exc:
        raise TemplateError(f"şablon YAML hatalı: {path}: {exc}") from exc
    if not isinstance(raw, dict) or not isinstance(raw.get("sablonlar"), dict):
        raise TemplateError("şablon dosyasında 'sablonlar' sözlüğü olmalı")
    extra_top = set(raw) - {"dil", "sablonlar"}
    if extra_top:
        raise TemplateError(f"bilinmeyen üst anahtar: {', '.join(sorted(map(str, extra_top)))}")

    blocks: dict = raw["sablonlar"]
    unknown = sorted(set(map(str, blocks)) - set(TEMPLATE_SPECS))
    if unknown:
        raise TemplateError(f"bilinmeyen şablon anahtarı: {', '.join(unknown)}")
    missing = sorted(set(TEMPLATE_SPECS) - set(map(str, blocks)) - set(OPTIONAL_DEFAULTS))
    if missing:
        raise TemplateError(f"eksik şablon: {', '.join(missing)}")
    texts = {key: _validate_text(key, blocks.get(key, OPTIONAL_DEFAULTS.get(key))) for key in TEMPLATE_SPECS}
    return Templates(texts, language=str(raw.get("dil", "tr")))
