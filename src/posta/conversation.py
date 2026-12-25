"""Görüşme durumu (5.1): bir mail zincirinin hangi aşamada olduğu ve müşterinin iletişim bilgisi.

Bu modül karar vermez, durumu tutar ve ilerletir. Cevabın ne olacağını `compose`, devralmayı
ve döngü sınırını 5.3 belirler. İletişim bilgisi KODDA çıkarılır, modele gitmez ve doğrudan
talep kaydına yazılır: e-posta `From` başlığından, ad görünen addan veya imzadan, telefon
mailin müşteriye ait kısmından (alıntı ve imza temizliğinden sonra, yani bizim kendi eski
cevabımızdaki numaralar sayılmaz).

Aşamalar yalnız ileri gider: bir görüşme "talep hazır"dan "soru"ya dönmez.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum, IntEnum

from .cleaning import CleanedMail, clean_email
from .compose import usable_name
from .masking import mask
from .models import Email
from .prefilter import _fold
from .understanding import Intent


class Stage(IntEnum):
    QUESTION = 0           # ilk mail, henüz cevaplanmadı
    ANSWERED = 1           # cevap verildi
    INTENT_SHOWN = 2       # adet/teklif niyeti belirdi
    CONTACT_REQUESTED = 3  # iletişim bilgisi eksik, istendi
    CONTACT_RECEIVED = 4   # teklif niyeti + tam iletişim, ama talep kalemleri henüz belli değil
    REQUEST_READY = 5      # teklif niyeti + tam iletişim + belli kalemler: talep hazır


@dataclass
class ContactInfo:
    email: str = ""
    name: str = ""
    phone: str = ""
    company: str = ""  # kodla güvenilir çıkarılamaz; müşteri yazarsa panelden/yanıttan dolar

    def merge(self, other: "ContactInfo") -> None:
        """Boş alanları `other`'dan doldurur; dolu bir alan ezilmez."""
        for name in ("email", "name", "phone", "company"):
            if not getattr(self, name) and getattr(other, name):
                setattr(self, name, getattr(other, name))


@dataclass(frozen=True)
class ConversationSettings:
    phone_required: bool = False  # telefon zorunluysa istenir, değilse e-posta yeter


class Owner(str, Enum):
    ASSISTANT = "asistan"      # asistan cevap verir
    HUMAN = "insan"            # ekip devraldı: asistan susar, mailler yalnız panele düşer
    HANDED_OFF = "devirde"     # sınır aşıldı, devir cevabı gitti: asistan susar


@dataclass
class Conversation:
    key: str
    contact: ContactInfo = field(default_factory=ContactInfo)
    stage: Stage = Stage.QUESTION
    quote_intent: bool = False  # adet/teklif niyeti en az bir kez belirdi
    message_ids: list[str] = field(default_factory=list)  # işlenen mailler (yinelenen işlemi önlemek için 6.1)
    auto_replies: int = 0  # gönderilen otomatik cevap sayısı (döngü koruması)
    contact_requests: int = 0  # iletişim bilgisi istenip cevapsız kalan tur sayısı
    offtopic_streak: int = 0   # arka arkaya konu dışı ("diger") mail sayısı
    owner: Owner = Owner.ASSISTANT
    owner_reason: str = ""     # insana/devire neden geçti (panelde gösterilir)


# ---------------------------------------------------------------------------
# Zincir anahtarı
# ---------------------------------------------------------------------------

_ID = re.compile(r"<[^<>\s]+>")


def thread_key(email: Email) -> str:
    """Aynı zincirdeki tüm mailler aynı anahtarı alır: `References`'ın ilk kimliği, yoksa
    `In-Reply-To`, yoksa mailin kendi `Message-ID`'si."""
    for header in ("References", "In-Reply-To"):
        found = _ID.findall(email.header(header))
        if found:
            return found[0].lower()
    return (_ID.findall(email.message_id) or [email.message_id.strip()])[0].lower()


# ---------------------------------------------------------------------------
# İletişim bilgisi çıkarma
# ---------------------------------------------------------------------------

_CLOSINGS = (
    "saygilarimla", "saygilar", "tesekkurler", "tesekkur ederim", "tesekkur ederiz", "iyi gunler",
    "iyi calismalar", "iyi aksamlar", "selamlar", "hayirli isler", "kolay gelsin", "best regards",
    "kind regards", "regards", "thanks", "thank you", "sevgiler",
)
_COMPANY_WORDS = re.compile(
    r"\b(a\.?\s?ş\.?|ltd|şti|san|tic|sanayi|ticaret|limited|anonim|inc|gmbh|tekstil|ve)\b", re.IGNORECASE
)
_NAME_TOKEN = re.compile(r"^[A-ZÇĞİÖŞÜ][a-zçğıöşü]+$")


def _is_closing(line: str) -> bool:
    folded = _fold(line).strip(" ,.!:;-")
    return any(folded == c or folded.startswith(c + " ") for c in _CLOSINGS)


def _looks_like_name(line: str) -> bool:
    text = line.strip().strip(",.;:")
    if _is_closing(text) or _COMPANY_WORDS.search(text):
        return False
    tokens = text.split()
    if not 2 <= len(tokens) <= 4:
        return False
    return all(_NAME_TOKEN.match(t) for t in tokens) and usable_name(text) is not None


def _name_from_text(cleaned: CleanedMail) -> str:
    """Kapanış cümlesinden (Saygılarımla, ...) hemen sonra gelen ad satırı; yoksa imzadaki ilk ad satırı."""
    body_lines = [ln for ln in cleaned.body.splitlines() if ln.strip()]
    for i, line in enumerate(body_lines[:-1]):
        if _is_closing(line):
            candidate = body_lines[i + 1]
            if _looks_like_name(candidate):
                return candidate.strip().strip(",.;:")
    for line in cleaned.signature.splitlines():
        if _looks_like_name(line):
            return line.strip().strip(",.;:")
    return ""


def extract_contact(email: Email, cleaned: CleanedMail | None = None) -> ContactInfo:
    """Mailden iletişim bilgisini çıkarır. Hiçbir şey tahmin edilmez: bulunamayan alan boş kalır."""
    cleaned = cleaned if cleaned is not None else clean_email(email)
    name = usable_name(email.sender_name) or _name_from_text(cleaned)

    text = cleaned.body + "\n" + cleaned.signature
    masked = mask(text)
    phones = [masked.mapping[k] for k in sorted(masked.mapping, key=_placeholder_order) if k.startswith("[TELEFON_")]
    return ContactInfo(email=email.sender.strip().lower(), name=name or "", phone=phones[0].strip() if phones else "")


def _placeholder_order(key: str) -> int:
    match = re.search(r"_(\d+)\]", key)
    return int(match.group(1)) if match else 0


def missing_contact_fields(contact: ContactInfo, settings: ConversationSettings = ConversationSettings()) -> list[str]:
    """Talebin tamamlanması için hâlâ eksik alanlar: `email`, `name`, `phone` (yalnız zorunluysa)."""
    missing = []
    if not contact.email:
        missing.append("email")
    if not contact.name:
        missing.append("name")
    if settings.phone_required and not contact.phone:
        missing.append("phone")
    return missing


# ---------------------------------------------------------------------------
# Durum ilerletme
# ---------------------------------------------------------------------------


def advance(
    conv: Conversation,
    email: Email,
    intent: Intent | None,
    *,
    settings: ConversationSettings = ConversationSettings(),
    contact: ContactInfo | None = None,
    replied: bool = True,
    has_items: bool = True,
) -> Stage:
    """Bir mail işlendikten sonra görüşmeyi günceller ve yeni aşamayı döndürür.

    `intent`: anlama katmanından niyet, anlama başarısızsa None. `replied`: bu mail için
    otomatik cevap gitti mi. `has_items`: talepte sorgulanabilir kalem var mı (talep hazır olması
    için gerekir). Aşama geri gitmez.
    """
    if email.message_id and email.message_id not in conv.message_ids:
        conv.message_ids.append(email.message_id)
    conv.contact.merge(contact if contact is not None else extract_contact(email))
    if replied:
        conv.auto_replies += 1
    if intent is Intent.QUANTITY_OR_QUOTE:
        conv.quote_intent = True
    conv.offtopic_streak = conv.offtopic_streak + 1 if intent is Intent.OTHER else 0

    complete = not missing_contact_fields(conv.contact, settings)
    if conv.quote_intent and not complete and replied:
        conv.contact_requests += 1
    if conv.quote_intent and complete:
        stage = Stage.REQUEST_READY if has_items else Stage.CONTACT_RECEIVED
    elif conv.quote_intent:
        stage = Stage.CONTACT_REQUESTED
    elif replied:
        stage = Stage.ANSWERED
    else:
        stage = Stage.QUESTION
    conv.stage = max(conv.stage, stage)
    return conv.stage


class ConversationStore:
    """Bellek içi görüşme kaydı. Kalıcı kayıt kuyrukla birlikte 6.1'de gelir."""

    def __init__(self) -> None:
        self._items: dict[str, Conversation] = {}

    def get_or_create(self, email: Email) -> Conversation:
        key = thread_key(email)
        if key not in self._items:
            self._items[key] = Conversation(key)
        return self._items[key]

    def __len__(self) -> int:
        return len(self._items)
