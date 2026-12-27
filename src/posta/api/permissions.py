"""Panel yetki alanları ve özel rollerin izin kuralları.

İzin alan başınadır ve iki seviyeden oluşur: `view` (görüntüle) ve `edit` (düzenle; görüntülemeyi de kapsar). API yolu
alana yolun ikinci parçasından bağlanır (`/api/catalog/...` -> katalog). Özel rollü kullanıcı için:
- eşlemesi olmayan yol reddedilir (varsayılan: kapalı);
- kullanıcı ve rol yönetimi yalnız yöneticiye aittir (özel rol ile yetki yükseltme yapılamaz);
- GET/HEAD `view` ya da `edit`, diğer yöntemler `edit` ister.
Yerleşik "operatör" rolü eskisi gibi çalışır (yönetici uçları kapalı, diğerleri açık).
"""

from __future__ import annotations

from dataclasses import dataclass

VIEW, EDIT = "view", "edit"
LEVELS = (VIEW, EDIT)
OPEN = "open"      # oturumu olan herkes (kendi bilgisi, durum, bildirim sayısı)
ADMIN = "admin"    # yalnız yönetici


@dataclass(frozen=True)
class Area:
    key: str
    label: str
    group: str
    hint: str
    prefixes: tuple[str, ...]
    sensitive: bool = False  # düzenleme yetkisi dikkatle verilmeli


AREAS: tuple[Area, ...] = (
    Area("talepler", "Müşteri talepleri", "Günlük iş", "Talepleri görür; düzenleyen durumunu değiştirir, devralır, not ekler.",
         ("requests", "conversations", "takeover", "giveback", "claims", "assignee")),
    Area("giden", "Giden mailler", "Günlük iş", "Taslak ve giden kuyruğu; düzenleyen taslağı onaylar ya da siler.", ("outbox", "queue")),
    Area("musteriler", "Müşteriler", "Günlük iş", "Müşteri kayıtları ve geçmişi.", ("customers",)),
    Area("katalog", "Katalog", "Ürün bilgisi", "Ürün, stok ve fiyat listesi; düzenleyen CSV yükler, toplu fiyat değiştirir.", ("catalog",), True),
    Area("stok", "Stok programı", "Ürün bilgisi", "Stok programı bağlantısı.", ("connector",), True),
    Area("firma", "Firma bilgileri", "Ürün bilgisi", "Müşteriye giden hazır cevaplar (adres, saatler, kargo).", ("company-info",)),
    Area("musteri_fiyat", "Müşteri fiyatları", "Ürün bilgisi", "Müşteriye özel fiyat ve iskontolar.", ("customer-prices",), True),
    Area("istatistik", "Özet ve raporlar", "Raporlar", "Sayılar, konular ve nedenler, haftalık özet.", ("stats", "measure")),
    Area("maliyet", "Maliyet", "Raporlar", "Yapay zekâ kullanım maliyeti ve fiyat ayarı.", ("usage", "pricing")),
    Area("gizlilik", "Gizlilik", "Yönetim", "Kişisel veri saklama ve silme.", ("privacy",), True),
    Area("gecmis", "Etkinlik geçmişi", "Yönetim", "Kim ne zaman ne yaptı kaydı.", ("audit",)),
    Area("ayarlar", "Ayarlar", "Yönetim", "Posta kutusu, yapay zekâ anahtarı, otomatik gönderim, form.", 
         ("settings", "oauth", "web-form-settings", "stock-display", "quote-settings", "lock"), True),
)
AREA_KEYS = tuple(a.key for a in AREAS)

_OPEN_SEGMENTS = {"me", "health", "logout", "password", "login", "notifications", "public"}
_ADMIN_SEGMENTS = {"users", "roles"}
_PREFIX = {p: a.key for a in AREAS for p in a.prefixes}

# Yerleşik operatörün panelde görünen yetkileri (arka uçta eski kural geçerlidir; bu yalnız menü içindir).
OPERATOR_PRESET = {"talepler": EDIT, "giden": EDIT, "musteriler": EDIT, "istatistik": VIEW}

MAX_ROLES = 20
MAX_NAME = 40
MAX_DESCRIPTION = 160


class RoleError(ValueError):
    pass


def segment_of(path: str) -> str:
    parts = [p for p in path.split("/") if p]
    return parts[1] if len(parts) >= 2 and parts[0] == "api" else (parts[0] if parts else "")


def area_for(path: str) -> str | None:
    """OPEN, ADMIN, bir alan anahtarı ya da None (eşleme yok: özel rol için kapalı)."""
    seg = segment_of(path)
    if path == "/saglik" or seg in _OPEN_SEGMENTS:
        return OPEN
    if seg in _ADMIN_SEGMENTS:
        return ADMIN
    return _PREFIX.get(seg)


def allows(perms: dict[str, str], path: str, method: str) -> bool:
    """Özel rolün bu isteğe izni var mı."""
    area = area_for(path)
    if area == OPEN:
        return True
    if area is None or area == ADMIN:
        return False
    have = perms.get(area)
    need = VIEW if method.upper() in ("GET", "HEAD", "OPTIONS") else EDIT
    return have == EDIT or (have == VIEW and need == VIEW)


def validate(raw: object) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise RoleError("izinler geçersiz")
    out: dict[str, str] = {}
    for key, level in raw.items():
        if key not in AREA_KEYS:
            raise RoleError(f"bilinmeyen alan: {key}")
        if level in ("", "none", None):
            continue
        if level not in LEVELS:
            raise RoleError(f"geçersiz seviye: {level}")
        out[key] = level
    if not out:
        raise RoleError("en az bir alana izin verin")
    return out


def check_name(name: str) -> str:
    name = " ".join(str(name).split())
    if not (2 <= len(name) <= MAX_NAME):
        raise RoleError(f"rol adı 2-{MAX_NAME} karakter olmalı")
    if any(ord(c) < 32 for c in name):
        raise RoleError("rol adında geçersiz karakter var")
    return name


def effective(role: str, role_id: int | None, perms: dict[str, str]) -> dict[str, str]:
    """Panelin menüsü için etkin izin haritası."""
    if role == "admin":
        return {k: EDIT for k in AREA_KEYS}
    if role_id is None:
        return dict(OPERATOR_PRESET)
    return dict(perms)


def describe_areas() -> list[dict]:
    return [{"key": a.key, "label": a.label, "group": a.group, "hint": a.hint, "sensitive": a.sensitive} for a in AREAS]
