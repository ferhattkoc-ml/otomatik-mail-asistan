"""Panelde seçilebilen modeller (elle model adı yazmak yerine liste).

`verified=True`: kimlik ve fiyat sağlayıcının kendi dokümanından alındı (Anthropic: platform.claude.com, Models
overview, 2026-12). `verified=False`: kimlik üçüncü taraf kaynaklara dayanıyor; kullanılamıyorsa panelden
"Servisten güncel listeyi getir" ile gerçek kimlikler çekilir. Fiyat yalnız doğrulanmış modellerde yazılır:
uydurma rakam gösterilmez. Fiyatlar 1 milyon token içindir (girdi / çıktı, USD).

`efforts`: modelde panelde sunulan efor seçenekleri. "off": düşünme kapalı (modelin izin verdiği yerde) ya da, kapatılamayan
modellerde, "modelin varsayılanı". Liste yalnız "off" ise efor ayarı gösterilmez.
"""

from __future__ import annotations

import json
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


def _claude(id: str, label: str, tier: str, price: str, note: str) -> ModelEntry:
    mode = anthropic_thinking_mode(id)
    return ModelEntry(id, label, tier, note, price, True, _ALL, mode != "forced")


CATALOG: dict[str, list[ModelEntry]] = {
    "anthropic": [
        _claude("claude-haiku-5-5", "Claude Haiku 5.5", "hizli", "$0.10 / $0.50", "En hızlı ve en ucuz. Ayıklama ve sınıflandırma için önerilir."),
        _claude("claude-sonnet-5-6", "Claude Sonnet 5.6", "dengeli", "$2 / $10", "Hız ve zekâ dengesi. Düşünme her zaman açık."),
        _claude("claude-sonnet-5-5", "Claude Sonnet 5.5", "dengeli", "$2 / $10", "Bir önceki Sonnet; düşünme kapatılabilir."),
        _claude("claude-opus-5-6", "Claude Opus 5.6", "guclu", "$4 / $20", "Güçlü ve pahalı; bu işler için genelde gerekmez."),
        _claude("claude-opus-5-5", "Claude Opus 5.5", "guclu", "$4 / $20", "Bir önceki Opus. Düşünme her zaman açık."),
        _claude("claude-fable-5-2", "Claude Fable 5.2", "guclu", "$8 / $40", "En güçlü ve en pahalı. Bu iş için gereğinden fazla."),
    ],
    "openai": [
        ModelEntry("gpt-6-luna", "GPT-6 Luna", "hizli", "OpenAI'nin en ucuz güncel modeli.", efforts=_LMH),
        ModelEntry("gpt-6.1-terra", "GPT-6.1 Terra", "dengeli", "Orta sınıf.", efforts=_LMH),
        ModelEntry("gpt-6.2-sol", "GPT-6.2 Sol", "dengeli", "Güçlü orta sınıf.", efforts=_LMH),
        ModelEntry("gpt-6.3-astra", "GPT-6.3 Astra", "guclu", "Amiral gemisi; pahalı.", efforts=_LMH),
        ModelEntry("gpt-4.1-mini", "GPT-4.1 mini", "hizli", "Eski nesil, ucuz.", efforts=["off"]),
    ],
    "gemini": [
        ModelEntry("gemini-4-hydrogen", "Gemini 4 Hydrogen", "hizli", "Hızlı ve ucuz.", verified=True),
        ModelEntry("gemini-4-neon", "Gemini 4 Neon", "dengeli", "Orta sınıf.", verified=True),
        ModelEntry("gemini-4-carbon", "Gemini 4 Carbon", "guclu", "En güçlü; pahalı.", verified=True),
        ModelEntry("gemini-2.5-flash", "Gemini 2.5 Flash", "hizli", "Eski nesil, ucuz.", verified=True, efforts=_LMH),
        ModelEntry("gemini-2.5-pro", "Gemini 2.5 Pro", "guclu", "Eski nesil, güçlü.", verified=True, efforts=["low", "medium", "high"],
                   can_disable_thinking=False),
    ],
    "groq": [
        ModelEntry("openai/gpt-oss-20b", "GPT-OSS 20B", "hizli", "Çok hızlı ve çok ucuz."),
        ModelEntry("openai/gpt-oss-120b", "GPT-OSS 120B", "dengeli", "Daha güçlü açık model."),
        ModelEntry("llama-3.1-8b-instant", "Llama 3.1 8B Instant", "hizli", "Küçük ve hızlı."),
        ModelEntry("llama-3.3-70b-versatile", "Llama 3.3 70B", "dengeli", "Genel amaçlı."),
    ],
    "deepseek": [
        ModelEntry("deepseek-v4-flash", "DeepSeek V4 Flash", "hizli", "Ucuz ve hızlı.", verified=True),
        ModelEntry("deepseek-v4-pro", "DeepSeek V4 Pro", "guclu", "Daha güçlü sürüm."),
    ],
    "custom": [],
}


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
