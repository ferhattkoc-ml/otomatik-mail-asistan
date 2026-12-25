"""Panelde seçilebilen modeller (elle model adı yazmak yerine liste).

`verified=True`: kimlik ve fiyat sağlayıcının kendi dokümanından alındı (resmî sayfalar; son teyit CATALOG_UPDATED). `verified=False`: kimlik üçüncü taraf kaynaklara dayanıyor; kullanılamıyorsa panelden
"Servisten güncel listeyi getir" ile gerçek kimlikler çekilir. Fiyat yalnız doğrulanmış modellerde yazılır:
uydurma rakam gösterilmez. Fiyatlar 1 milyon token içindir (girdi / çıktı, USD).

`efforts`: modelde panelde sunulan efor seçenekleri. "off": düşünme kapalı (modelin izin verdiği yerde) ya da, kapatılamayan
modellerde, "modelin varsayılanı". Liste yalnız "off" ise efor ayarı gösterilmez.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

from .providers import EFFORTS, ProviderConfig, ProviderError, Transport, anthropic_thinking_mode

_ALL = list(EFFORTS)
_LMH = ["off", "low", "medium", "high"]


@dataclass(frozen=True)
class ModelEntry:
    id: str
    label: str
    tier: str  # "hizli" | "dengeli" | "guclu"
    note: str = ""
    price: str = ""  # "$2 / $10" ya da boş (doğrulanmamış)
    verified: bool = False
    efforts: list[str] = field(default_factory=lambda: ["off"])
    can_disable_thinking: bool = True  # "off" gerçekten düşünmeyi kapatıyor mu, yoksa model varsayılanı mı

    def as_dict(self) -> dict:
        return asdict(self)


CATALOG_UPDATED = "2026-12-25"  # listenin resmî sayfalardan son teyit tarihi

_NOEFFORT = ["off"]


def _claude(id: str, label: str, tier: str, price: str, note: str, efforts: list[str] | None = None) -> ModelEntry:
    mode = anthropic_thinking_mode(id)
    return ModelEntry(id, label, tier, note, price, True, efforts or _ALL, mode != "forced")


def _m(id: str, label: str, tier: str, price: str, note: str, efforts: list[str] | None = None,
       verified: bool = True) -> ModelEntry:
    return ModelEntry(id, label, tier, note, price, verified, efforts or ["off"])


CATALOG: dict[str, list[ModelEntry]] = {
    # Kaynak: platform.claude.com/docs/en/models/overview. Mythos yalnız doğrulanmış kuruluşlara açık, listede yok.
    "anthropic": [
        _claude("claude-haiku-5-5", "Claude Haiku 5.5", "hizli", "$0.10 / $0.50", "En hızlı ve en ucuz. Ayıklama ve sınıflandırma için önerilir."),
        _claude("claude-haiku-4-5", "Claude Haiku 4.5", "hizli", "$1 / $5", "Eski nesil; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-sonnet-5-6", "Claude Sonnet 5.6", "dengeli", "$2 / $10", "Hız ve zekâ dengesi. Düşünme her zaman açık."),
        _claude("claude-sonnet-5-5", "Claude Sonnet 5.5", "dengeli", "$2 / $10", "Bir önceki Sonnet; düşünme kapatılabilir."),
        _claude("claude-sonnet-5", "Claude Sonnet 5", "dengeli", "$2 / $10", "Eski sürüm; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-sonnet-4-6", "Claude Sonnet 4.6", "dengeli", "$3 / $15", "Eski nesil; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-opus-5-6", "Claude Opus 5.6", "guclu", "$4 / $20", "Güçlü ve pahalı; bu işler için genelde gerekmez."),
        _claude("claude-opus-5-5", "Claude Opus 5.5", "guclu", "$4 / $20", "Bir önceki Opus. Düşünme her zaman açık."),
        _claude("claude-opus-5", "Claude Opus 5", "guclu", "$5 / $25", "Eski sürüm."),
        _claude("claude-opus-4-8", "Claude Opus 4.8", "guclu", "$5 / $25", "Eski nesil; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-opus-4-7", "Claude Opus 4.7", "guclu", "$5 / $25", "Eski nesil; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-opus-4-6", "Claude Opus 4.6", "guclu", "$5 / $25", "Eski nesil; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-opus-4-5", "Claude Opus 4.5", "guclu", "$5 / $25", "Eski nesil; efor ayarı sunulmaz.", _NOEFFORT),
        _claude("claude-fable-5-2", "Claude Fable 5.2", "guclu", "$8 / $40", "En güçlü güncel model. Bu iş için gereğinden fazla."),
        _claude("claude-fable-5-1", "Claude Fable 5.1", "guclu", "$10 / $50", "Eski sürüm, daha pahalı."),
        _claude("claude-fable-5", "Claude Fable 5", "guclu", "$10 / $50", "Eski sürüm, daha pahalı."),
    ],
    # Kaynak: developers.openai.com/api/docs/models ve /pricing (standart fiyat, 272K'ya kadar bağlam).
    # Kısıtlı erişimli siber/biyoloji/hukuk/sağlık yapılandırmaları, ses/görsel/gömme modelleri listede yok.
    "openai": [
        _m("gpt-6-luna", "GPT-6 Luna", "hizli", "$0.10 / $0.50", "En verimli model; yüksek hacimli işler için.", _LMH),
        _m("gpt-5.6-luna", "GPT-5.6 Luna", "hizli", "$0.20 / $1.20", "Bir önceki nesil.", _LMH),
        _m("gpt-5.4-nano", "GPT-5.4 nano", "hizli", "$0.20 / $1.25", "Eski nesil, çok ucuz.", _LMH),
        _m("gpt-5.4-mini", "GPT-5.4 mini", "hizli", "$0.75 / $4.50", "Eski nesil, küçük.", _LMH),
        _m("gpt-4.1-mini", "GPT-4.1 mini", "hizli", "$0.40 / $1.60", "Eski nesil; efor ayarı yok."),
        _m("gpt-4o-mini", "GPT-4o mini", "hizli", "$0.15 / $0.60", "Eski nesil; efor ayarı yok."),
        _m("gpt-6.1-terra", "GPT-6.1 Terra", "dengeli", "$1 / $5", "Orta sınıf.", _LMH),
        _m("gpt-6.2-sol", "GPT-6.2 Sol", "dengeli", "$2 / $10", "Günlük işler için önerilen model.", _LMH),
        _m("gpt-6.1-sol", "GPT-6.1 Sol", "dengeli", "$2 / $10", "Bir önceki Sol.", _LMH),
        _m("gpt-6-sol", "GPT-6 Sol", "dengeli", "$2 / $10", "Eski Sol.", _LMH),
        _m("gpt-5.6-terra", "GPT-5.6 Terra", "dengeli", "$2 / $12", "Bir önceki nesil.", _LMH),
        _m("gpt-5.4", "GPT-5.4", "dengeli", "$2.50 / $15", "Eski nesil.", _LMH),
        _m("gpt-5.2", "GPT-5.2", "dengeli", "$1.75 / $14", "Eski nesil.", _LMH),
        _m("gpt-5.1", "GPT-5.1", "dengeli", "$1.25 / $10", "Eski nesil.", _LMH),
        _m("gpt-4.1", "GPT-4.1", "dengeli", "$2 / $8", "Eski nesil; efor ayarı yok."),
        _m("gpt-4o", "GPT-4o", "dengeli", "$2.50 / $10", "Eski nesil; efor ayarı yok."),
        _m("gpt-6.3-astra", "GPT-6.3 Astra", "guclu", "$8 / $40", "Amiral gemisi; pahalı.", _LMH),
        _m("gpt-6.2-astra", "GPT-6.2 Astra", "guclu", "$8 / $40", "Bir önceki Astra.", _LMH),
        _m("gpt-6-astra", "GPT-6 Astra", "guclu", "$10 / $50", "İlk Astra; en pahalılardan.", _LMH),
        _m("gpt-5.6-sol", "GPT-5.6 Sol", "guclu", "$5 / $30", "Bir önceki nesil.", _LMH),
        _m("gpt-5.5", "GPT-5.5", "guclu", "$5 / $30", "Eski nesil.", _LMH),
        _m("gpt-5.5-pro", "GPT-5.5 Pro", "guclu", "$30 / $180", "Çok pahalı; bu iş için gereksiz.", _LMH),
        _m("gpt-5.4-pro", "GPT-5.4 Pro", "guclu", "$30 / $180", "Çok pahalı; bu iş için gereksiz.", _LMH),
        _m("gpt-5.2-pro", "GPT-5.2 Pro", "guclu", "$21 / $168", "Çok pahalı; bu iş için gereksiz.", _LMH),
    ],
    # Kaynak: ai.google.dev/gemini-api/docs/models, /pricing, /deprecations. Kapatılmış modeller (2.0, 2.5 Flash/Pro,
    # 3 Pro Preview, 4 Argon) listede yok. Efor değerleri sayfada belirtilmediği için Gemini'de efor sunulmaz.
    "gemini": [
        _m("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", "hizli", "$0.30 / $2.50", "Hızlı ve ucuz."),
        _m("gemini-3.1-flash-lite", "Gemini 3.1 Flash-Lite", "hizli", "$0.25 / $1.50", "Kapanış tarihi: 7 Mayıs 2027."),
        _m("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite", "hizli", "$0.10 / $0.40", "Eski nesil; yalnız önceden kullananlara açık."),
        _m("gemini-4-hydrogen", "Gemini 4 Hydrogen", "hizli", "$1.50 / $7.50", "Hızlı ve ucuz."),
        _m("gemini-helium", "Gemini Helium", "hizli", "$1.50 / $7.50", "Aralık 2026 çıkışlı; ücretsiz katman var."),
        _m("gemini-3-flash-preview", "Gemini 3 Flash (önizleme)", "dengeli", "$0.50 / $3", "Önizleme; yerine 3.6 Flash önerilir."),
        _m("gemini-3.6-flash", "Gemini 3.6 Flash", "dengeli", "$0.75 / $3.75", "Fiyat 1 Ocak 2027'de $1.50 / $7.50 olur."),
        _m("gemini-3.8-flash", "Gemini 3.8 Flash", "dengeli", "$0.75 / $3.75", "Fiyat 1 Ocak 2027'de $1.50 / $7.50 olur."),
        _m("gemini-4-neon", "Gemini 4 Neon", "dengeli", "$3 / $15", "Orta sınıf."),
        _m("gemini-3.1-pro-preview", "Gemini 3.1 Pro (önizleme)", "guclu", "$2 / $12", "Önizleme; 200K bağlama kadar fiyat."),
        _m("gemini-4-carbon", "Gemini 4 Carbon", "guclu", "$4 / $20", "En güçlü; pahalı."),
    ],
    # Kaynak: console.groq.com/docs/models ve /deprecations. Fiyatı sayfada olmayan modellerde fiyat boş.
    "groq": [
        _m("openai/gpt-oss-20b", "GPT-OSS 20B", "hizli", "$0.17 / $0.36", "Çok hızlı ve çok ucuz."),
        _m("openai/gpt-oss-120b", "GPT-OSS 120B", "dengeli", "$0.33 / $0.71", "Daha güçlü açık model."),
        _m("qwen/qwen3.8-27b", "Qwen 3.8 27B (önizleme)", "dengeli", "$0.80 / $4", "Önizleme; üretimde kullanmayın."),
        _m("meta-models/muse-spark-open", "Muse Spark Open (önizleme)", "dengeli", "", "Önizleme, kurumsal; fiyat sayfada yok."),
        _m("minimaxai/minimax-m2.7", "MiniMax M2.7 (önizleme)", "guclu", "", "Önizleme, kurumsal; fiyat sayfada yok."),
        _m("llama-3.1-8b-instant", "Llama 3.1 8B Instant", "hizli", "", "Sayfa üretimde diyor ama kapanış tarihi (16 Ağu 2026) geçti; çalışmayabilir."),
        _m("llama-3.3-70b-versatile", "Llama 3.3 70B", "dengeli", "", "Sayfa üretimde diyor ama kapanış tarihi (16 Ağu 2026) geçti; çalışmayabilir."),
    ],
    # Kaynak: api-docs.deepseek.com (fiyat: yoğun olmayan saat, önbelleksiz; yoğun saatte iki katı).
    "deepseek": [
        _m("deepseek-flash", "DeepSeek Flash (V4.1)", "hizli", "$0.15 / $0.60", "Ucuz ve hızlı; eski adı deepseek-v4-flash da çalışır."),
        _m("deepseek-v4-pro", "DeepSeek V4 Pro", "guclu", "$0.66 / $1.98", "Daha güçlü sürüm."),
    ],
}


def catalog_prices() -> dict[str, tuple[Decimal, Decimal]]:
    """Katalogdaki fiyatlı modeller: model kimliği -> (girdi, çıktı) USD / 1 milyon token. Maliyet hesabının varsayılanı."""
    out: dict[str, tuple[Decimal, Decimal]] = {}
    for entries in CATALOG.values():
        for e in entries:
            parts = [x.strip().lstrip("$") for x in e.price.split("/")]
            if len(parts) == 2:
                try:
                    out[e.id] = (Decimal(parts[0]), Decimal(parts[1]))
                except InvalidOperation:
                    continue
    return out


def catalog_for_panel() -> dict[str, list[dict]]:
    return {pid: [m.as_dict() for m in entries] for pid, entries in CATALOG.items()}


# --- servisten güncel liste ----------------------------------------------------------------------------------

_SKIP = ("embed", "whisper", "tts", "dall-e", "image", "audio", "moderation", "realtime", "transcribe", "vision-exp",
         "guard", "rerank", "speech", "video", "imagen", "veo", "lyria", "aqa")


def _get(url: str, headers: dict[str, str], transport: Transport | None) -> dict:
    try:
        status, raw = transport(url, headers, b"", 20.0) if transport else _get_urllib(url, headers)
    except OSError as exc:
        raise ProviderError(f"servise ulaşılamadı: {exc}", retryable=True) from None
    if status != 200:
        raise ProviderError(f"liste alınamadı (HTTP {status})", status=status)
    try:
        return json.loads(raw)
    except ValueError:
        raise ProviderError("liste beklenen biçimde değil") from None


def _get_urllib(url: str, headers: dict[str, str]) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 - adres sağlayıcı sabiti ya da yönetici girdisi
            return resp.status, resp.read(2_000_000)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(2000)


def live_models(config: ProviderConfig, transport: Transport | None = None) -> list[dict]:
    """Servisin kendi model listesi (anahtar gerekir). Yalnız sohbet/metin modelleri; kimlik ve görünen ad."""
    from .providers import _REGISTRY  # noqa: PLC0415

    info = _REGISTRY[config.provider]
    base = (config.base_url or info.base_url or "").rstrip("/")
    out: list[dict] = []
    if config.provider == "anthropic":
        data = _get(f"{base or 'https://api.anthropic.com'}/v1/models?limit=100",
                    {"x-api-key": config.api_key, "anthropic-version": "2023-06-01"}, transport)
        out = [{"id": m["id"], "label": m.get("display_name") or m["id"]} for m in data.get("data", []) if "id" in m]
    elif config.provider == "gemini":
        data = _get(f"{base or 'https://generativelanguage.googleapis.com'}/v1beta/models?pageSize=200",
                    {"x-goog-api-key": config.api_key}, transport)
        for m in data.get("models", []):
            if "generateContent" in (m.get("supportedGenerationMethods") or []):
                mid = str(m.get("name", "")).removeprefix("models/")
                out.append({"id": mid, "label": m.get("displayName") or mid})
    else:  # OpenAI ve OpenAI uyumlular
        data = _get(f"{base or 'https://api.openai.com'}/v1/models", {"authorization": f"Bearer {config.api_key}"}, transport)
        out = [{"id": m["id"], "label": m["id"]} for m in data.get("data", []) if "id" in m]
    return sorted((m for m in out if not any(s in m["id"].lower() for s in _SKIP)), key=lambda m: m["id"])
