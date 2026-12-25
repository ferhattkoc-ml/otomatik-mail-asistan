"""Sektör profili yükleme.

Sektöre özgü her şey bir YAML profil dosyasındadır: hangi alanlar sorulur, katalog
nerede, fiyat/KDV sütunları hangileri, devir kimlere gider. Yeni sektör eklemek dosya
yazmaktır.

Alan adları kodda SQL sütunu olarak kullanılacağı için burada sıkı bir beyaz listeye
bağlanır (küçük harf, rakam, alt çizgi). Model çıktısından hiçbir zaman alan adı
türetilmez.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .prefilter import _fold

_IDENT = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


class ProfileError(ValueError):
    """Profil dosyası okunamadı veya geçersiz."""


def _to_decimal(value: object) -> Decimal:
    try:
        return Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueError(f"sayı değil: {value!r}") from exc


class PatternSpec(BaseModel):
    """Tek bir kalıp: tüm ifadeye uyan regex, 1. grup sayı, çarpanla çarpılır (ör. M3 -> 3 mm)."""

    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    regex: str = Field(alias="desen")
    factor: Decimal = Field(default=Decimal(1), alias="carpan")

    @field_validator("factor", mode="before")
    @classmethod
    def _factor(cls, v: object) -> Decimal:
        return _to_decimal(v)

    @model_validator(mode="after")
    def _check(self) -> "PatternSpec":
        try:
            compiled = re.compile(self.regex)
        except re.error as exc:
            raise ValueError(f"desen geçersiz: {exc}") from exc
        if compiled.groups < 1:
            raise ValueError("desen en az bir yakalama grubu içermeli (sayı)")
        if self.factor <= 0:
            raise ValueError("çarpan pozitif olmalı")
        return self


class FieldSpec(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    name: str = Field(alias="ad")
    question: str = Field(alias="soru")
    type: Literal["metin", "sayi"] = Field(alias="tip")
    required: bool = Field(default=False, alias="zorunlu")
    # False ise alan yalnız müşteriden sorulur (ör. adet), katalogda sütunu yoktur.
    in_catalog: bool = Field(default=True, alias="katalogda")

    # --- normalizasyon (2.2) ---
    # Metin alanı: katalog değeri -> müşterinin kullanabileceği ifadeler
    synonyms: dict[str, list[str]] = Field(default_factory=dict, alias="esanlamlilar")
    # Sayı alanı: birim grubu adı, birim yazılmadıysa varsayılan birim, tam sayı mı
    unit_group: str | None = Field(default=None, alias="birim_grubu")
    default_unit: str | None = Field(default=None, alias="varsayilan_birim")
    integer: bool = Field(default=False, alias="tamsayi")
    patterns: list[PatternSpec] = Field(default_factory=list, alias="desenler")
    # Sayı alanı: "3x4" gibi iki ölçünün çarpımı değer sayılsın mı (ör. halı alanı, yalnız metre ölçüleri).
    product: bool = Field(default=False, alias="carpim")
    # Cevapta kaydın kısa tarifinde bu alanın nasıl yazılacağı; "{}" değerin yeridir.
    display: str = Field(default="{}", alias="gosterim")
    # Panelde (ürün ekleme formu) görünen ad; yoksa alan adından türetilir ("cap_mm" -> "Cap mm").
    label: str | None = Field(default=None, alias="etiket")
    # Anlama katmanı için kısa ipucu (müşterinin bu alanı nasıl yazdığına dair); isteğe bağlı.
    hint: str | None = Field(default=None, alias="ipucu")

    @model_validator(mode="after")
    def _check(self) -> "FieldSpec":
        if not _IDENT.match(self.name):
            raise ValueError(f"geçersiz alan adı: {self.name!r} (küçük harf, rakam, alt çizgi)")
        if not self.question.strip():
            raise ValueError(f"{self.name}: soru boş olamaz")
        if self.label is not None and (not self.label.strip() or len(self.label) > 40):
            raise ValueError(f"{self.name}: etiket boş ya da çok uzun")
        if self.hint is not None and not self.hint.strip():
            raise ValueError(f"{self.name}: ipucu boş olamaz")
        rest = self.display.replace("{}", "", 1)
        if self.display.count("{}") != 1 or "{" in rest or "}" in rest:
            raise ValueError(f"{self.name}: gosterim tam bir adet {{}} içermeli")
        if self.type == "sayi" and self.synonyms:
            raise ValueError(f"{self.name}: eşanlamlılar yalnız metin alanlarında kullanılır")
        if self.type == "metin" and (self.unit_group or self.default_unit or self.patterns or self.integer):
            raise ValueError(f"{self.name}: birim/desen/tamsayı yalnız sayı alanlarında kullanılır")
        if self.product and (self.type != "sayi" or not self.unit_group):
            raise ValueError(f"{self.name}: carpim yalnız birim grubu olan sayı alanlarında kullanılır")
        if bool(self.unit_group) != bool(self.default_unit):
            raise ValueError(f"{self.name}: birim_grubu ve varsayilan_birim birlikte verilmeli")
        seen: dict[str, str] = {}
        for canonical, phrases in self.synonyms.items():
            if not canonical.strip() or not phrases:
                raise ValueError(f"{self.name}: {canonical!r} için ifade listesi boş")
            for phrase in [canonical, *phrases]:
                key = _fold(str(phrase)).strip()
                if not key:
                    raise ValueError(f"{self.name}: boş ifade ({canonical})")
                if key in seen and seen[key] != canonical:
                    raise ValueError(
                        f"{self.name}: {phrase!r} hem {seen[key]!r} hem {canonical!r} için tanımlı"
                    )
                seen[key] = canonical
        return self


class Handoff(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    default: str = Field(default="ekibimize iletildi", alias="varsayilan")
    contacts: dict[str, str] = Field(default_factory=dict, alias="kisiler")


class Profile(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    name: str = Field(alias="ad")
    catalog_path: Path = Field(alias="katalog")
    # İsteğe bağlı: bu sektöre özel cevap şablonları (yoksa genel şablonlar kullanılır).
    template_path: Path | None = Field(default=None, alias="sablon")
    fields: list[FieldSpec] = Field(alias="alanlar", min_length=1)
    code_field: str = Field(default="kod", alias="kod_alani")
    stock_field: str | None = Field(default=None, alias="stok_alani")
    price_field: str | None = Field(default=None, alias="fiyat_alani")
    currency_field: str | None = Field(default=None, alias="para_birimi_alani")
    vat_status_field: str | None = Field(default=None, alias="kdv_durumu_alani")
    vat_rate_field: str | None = Field(default=None, alias="kdv_orani_alani")
    updated_field: str | None = Field(default=None, alias="guncelleme_alani")
    # Miktar sorulan alan (katalogda sütunu olmayan, sayı). Stok yeterliliği için kullanılır.
    quantity_field: str | None = Field(default=None, alias="miktar_alani")
    max_catalog_age_days: int = Field(default=30, ge=1, alias="katalog_azami_yas_gun")
    handoff: Handoff = Field(default_factory=Handoff, alias="devir")
    # birim grubu -> {birim takma adı: temel birime çarpan}, ör. uzunluk: {mm: 1, cm: 10}
    unit_groups: dict[str, dict[str, Decimal]] = Field(default_factory=dict, alias="birim_gruplari")

    @field_validator("unit_groups", mode="before")
    @classmethod
    def _units(cls, v: object) -> object:
        if isinstance(v, dict):
            return {
                g: {u: _to_decimal(f) for u, f in units.items()} if isinstance(units, dict) else units
                for g, units in v.items()
            }
        return v

    @model_validator(mode="after")
    def _check(self) -> "Profile":
        names = [f.name for f in self.fields]
        if len(set(names)) != len(names):
            raise ValueError("alanlar listesinde yinelenen ad var")
        special = [
            self.code_field, self.stock_field, self.price_field, self.currency_field,
            self.vat_status_field, self.vat_rate_field, self.updated_field,
        ]
        for col in special:
            if col is not None and not _IDENT.match(col):
                raise ValueError(f"geçersiz sütun adı: {col!r}")
        used = [c for c in special if c is not None] + names
        if len(set(used)) != len(used):
            raise ValueError("bir sütun adı birden fazla amaçla kullanılamaz")
        for f in self.fields:
            if f.unit_group:
                group = self.unit_groups.get(f.unit_group)
                if group is None:
                    raise ValueError(f"{f.name}: birim grubu tanımlı değil: {f.unit_group}")
                folded = {_fold(u).strip(): u for u in group}
                if _fold(f.default_unit or "").strip() not in folded:
                    raise ValueError(f"{f.name}: varsayilan_birim grupta yok: {f.default_unit}")
        for gname, group in self.unit_groups.items():
            if any(factor <= 0 for factor in group.values()):
                raise ValueError(f"birim grubu {gname}: çarpanlar pozitif olmalı")
            folded_keys = [_fold(u).strip() for u in group]
            if len(set(folded_keys)) != len(folded_keys):
                raise ValueError(f"birim grubu {gname}: yinelenen birim")
        if self.quantity_field is not None:
            if self.quantity_field not in names:
                raise ValueError(f"miktar_alani alanlar içinde yok: {self.quantity_field}")
            qf = self.field(self.quantity_field)
            if qf.in_catalog or qf.type != "sayi":
                raise ValueError("miktar_alani katalogda sütunu olmayan bir sayı alanı olmalı (katalogda: false)")
        if self.price_field and not (self.currency_field and self.vat_status_field):
            raise ValueError(
                "fiyat_alani verildiyse para_birimi_alani ve kdv_durumu_alani da verilmeli "
                "(para birimi veya KDV bilgisi olmayan fiyat yazılmaz)"
            )
        if not self.price_field and (self.currency_field or self.vat_status_field or self.vat_rate_field):
            raise ValueError("para birimi/KDV sütunları fiyat_alani olmadan anlamsız")
        return self

    @property
    def field_names(self) -> list[str]:
        return [f.name for f in self.fields]

    def field(self, name: str) -> FieldSpec:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(name)

    def catalog_columns(self) -> list[str]:
        """Katalog dosyasında bulunması gereken tüm sütunlar (beyaz liste)."""
        cols = [self.code_field, *[f.name for f in self.fields if f.in_catalog]]
        for extra in (
            self.stock_field, self.price_field, self.currency_field,
            self.vat_status_field, self.vat_rate_field, self.updated_field,
        ):
            if extra:
                cols.append(extra)
        return cols


def load_profile(path: str | Path, base_dir: str | Path | None = None) -> Profile:
    """Profili yükler. Katalog yolu `base_dir`e göre çözülür (varsayılan: profil dosyasının klasörü)."""
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ProfileError(f"profil okunamadı: {path}: {exc.strerror}") from exc
    except yaml.YAMLError as exc:
        raise ProfileError(f"profil YAML hatalı: {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ProfileError(f"profil bir YAML sözlüğü olmalı: {path}")
    try:
        profile = Profile.model_validate(raw)
    except ValidationError as exc:
        lines = [f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()]
        raise ProfileError(f"profil geçersiz ({path}):\n  " + "\n  ".join(lines)) from exc
    base = Path(base_dir) if base_dir is not None else path.parent
    if not profile.catalog_path.is_absolute():
        profile = profile.model_copy(update={"catalog_path": (base / profile.catalog_path).resolve()})
    if profile.template_path is not None and not profile.template_path.is_absolute():
        profile = profile.model_copy(update={"template_path": (base / profile.template_path).resolve()})
    return profile
