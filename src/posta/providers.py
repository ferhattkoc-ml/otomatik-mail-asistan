"""Model sağlayıcı bağlayıcıları: Anthropic (Claude), OpenAI, Google (Gemini).

Çekirdek bir sağlayıcıyı tanımaz (`ModelClient` arayüzü, bkz. `model_client`). Hangi
sağlayıcının, hangi modelin ve hangi API anahtarının kullanılacağı bir `ProviderConfig` ile
gelir; panel bu ayarı kaydeder (adım 9.x), burası yalnız onu istemciye çevirir:

    client = make_client(ProviderConfig("anthropic", "claude-haiku-5-5", api_key))

Ortam değişkeni okumaz, anahtarı dosyaya yazmaz. Anahtar hiçbir hata mesajına, log'a veya
`repr`'e girmez. Bağımlılık eklememek için HTTP standart kütüphaneyle yapılır; ağ, test için
`transport` parametresiyle değiştirilebilir.

Sağlayıcı hatası `ProviderError` olarak çıkar; `retryable` ağ/kota/sunucu hatalarını (yeniden
denenebilir) kullanıcı hatalarından (yanlış anahtar, yanlış model) ayırır. Yeniden deneme
mantığı bu dosyada değil, kuyruk katmanındadır (6.x).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from typing import Callable

from .model_client import ModelClient, ModelRequest, ModelResponse

Transport = Callable[[str, dict[str, str], bytes, float], tuple[int, bytes]]


class ProviderError(Exception):
    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


EFFORTS = ("off", "low", "medium", "high", "xhigh", "max")
# Efor -> düşünme token bütçesi (yalnız Gemini 2.5). Çıktı sınırına eklenir ki düşünme cevabı yemesin.
_BUDGET = {"low": 1024, "medium": 4096, "high": 8192}
# Anthropic: düşünme çıktı sınırından düşer; efora göre pay bırakılır ki JSON yarım kalmasın.
_HEADROOM = {"off": 0, "low": 1024, "medium": 2048, "high": 4096, "xhigh": 8192, "max": 16384}
# Resmi dokümana göre (platform.claude.com, Models overview + Effort + Turn off thinking):
# bu modellerde düşünme HER ZAMAN açıktır; `thinking.type=disabled` 400 verir, yalnız efor ayarlanır.
_THINKING_FORCED = ("claude-fable-", "claude-mythos-", "claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6")
_THINKING_BETWEEN_TOOLS = ("claude-sonnet-5-5",)  # kapatmak için `between_tools` (en çok high eforda)


def anthropic_thinking_mode(model: str) -> str:
    """"forced" | "between_tools" | "disabled": modelin ön düşünmeyi kapatma biçimi."""
    m = model.lower()
    if m.startswith(_THINKING_FORCED):
        return "forced"
    if m.startswith(_THINKING_BETWEEN_TOOLS):
        return "between_tools"
    return "disabled"


@dataclass(frozen=True)
class ProviderConfig:
    provider: str  # "anthropic" | "openai" | "gemini"
    model: str
    api_key: str = field(repr=False)  # repr'e girmez
    base_url: str | None = None  # vekil sunucu / uyumlu uç için, boşsa sağlayıcının kendi adresi
    timeout: float = 60.0
    # Bu görevler (alan ayıklama, metin cilası) akıl yürütme gerektirmez. Düşünme açıkken model
    # yüzlerce token harcar: maliyet artar ve düşünme çıktı sınırını yerse JSON yarım kalır.
    # Anthropic'te her zaman, Gemini'de yalnız "flash" modellerde (diğerleri kapatılamaz) uygulanır.
    disable_thinking: bool = True
    # Akıl yürütme eforu: "off" (kapalı, varsayılan), "low", "medium", "high". Yalnız bunu destekleyen
    # modellerde anlamlıdır (Claude, OpenAI akıl yürüten modeller, Gemini); "off" eski davranıştır.
    effort: str = "off"
    # OpenAI uyumlu üçüncü taraf uçlar (Groq, DeepSeek...) `max_completion_tokens` yerine `max_tokens` ister.
    compat: bool = False

    def __post_init__(self) -> None:
        if self.effort not in EFFORTS:
            raise ValueError(f"efor geçersiz: {self.effort!r}")
        if not self.model.strip():
            raise ValueError("model boş olamaz")
        if not self.api_key.strip():
            raise ValueError("API anahtarı boş olamaz")


def _urllib_transport(url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, body, headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - https adresleri
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ProviderError(f"ağ hatası: {type(exc).__name__}", retryable=True) from None


def _error_message(status: int, raw: bytes) -> str:
    """Sağlayıcının hata metninden yalnız kısa mesajı alır (anahtar içermez, istek gövdesi içermez)."""
    try:
        data = json.loads(raw)
        err = data.get("error", data)
        message = err.get("message") if isinstance(err, dict) else str(err)
    except (ValueError, AttributeError):
        message = None
    return f"HTTP {status}: {(message or 'ayrıntı yok')[:200]}"


class _BaseClient:
    def __init__(self, config: ProviderConfig, transport: Transport | None = None) -> None:
        self._config = config
        self._transport = transport or _urllib_transport

    def _post(self, url: str, headers: dict[str, str], payload: dict) -> dict:
        status, raw = self._transport(
            url, {"content-type": "application/json", **headers}, json.dumps(payload).encode("utf-8"),
            self._config.timeout,
        )
        if status >= 400:
            raise ProviderError(
                _error_message(status, raw).replace(self._config.api_key, "***"), status=status, retryable=status in (408, 409, 429) or status >= 500
            )
        try:
            return json.loads(raw)
        except ValueError:
            raise ProviderError("sağlayıcı yanıtı JSON değil") from None

    def _response(self, text: str, input_tokens: int, output_tokens: int, cached: int = 0) -> ModelResponse:
        # Fiyat tablosu ayarlanan model adıyla eşleşsin diye yapılandırmadaki ad yazılır.
        return ModelResponse(text, self._config.model, int(input_tokens), int(output_tokens), int(cached))


class AnthropicClient(_BaseClient):
    DEFAULT_URL = "https://api.anthropic.com"

    def complete(self, request: ModelRequest) -> ModelResponse:
        base = (self._config.base_url or self.DEFAULT_URL).rstrip("/")
        effort = self._config.effort
        mode = anthropic_thinking_mode(self._config.model)
        headers = {"x-api-key": self._config.api_key, "anthropic-version": "2023-06-01"}
        body: dict = {"model": self._config.model}
        if effort != "off":
            body["output_config"] = {"effort": effort}
            headers["anthropic-version"] = "2026-10-21"
        # "Düşünme kapalı" yalnız onu kabul eden modelde, efor ayarlanmamışken gönderilir (aksi 400 verir).
        if effort == "off" and self._config.disable_thinking:
            if mode == "disabled":
                body["thinking"] = {"type": "disabled"}
            elif mode == "between_tools":
                body["thinking"] = {"type": "between_tools"}
                headers["anthropic-version"] = "2026-10-21"
        # Düşünme çıktı sınırından düşer; açık olabileceği her durumda pay bırakılır ki JSON yarım kalmasın.
        headroom = _HEADROOM[effort] if effort != "off" else (_HEADROOM["medium"] if mode == "forced" else 0)
        body["max_tokens"] = request.max_output_tokens + headroom
        body["system"] = [{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}]  # önbellek
        body["messages"] = [{"role": "user", "content": request.user}]
        data = self._post(f"{base}/v1/messages", headers, body)
        try:
            text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
            u = data["usage"]
            cached = u.get("cache_read_input_tokens", 0) or 0
            created = u.get("cache_creation_input_tokens", 0) or 0
            # Anthropic `input_tokens`'a önbellek okuma/yazmayı katmaz; bizde toplam girdi.
            return self._response(text, u["input_tokens"] + cached + created, u["output_tokens"], cached)
        except (KeyError, TypeError):
            raise ProviderError("Anthropic yanıtı beklenen biçimde değil") from None


class OpenAIClient(_BaseClient):
    DEFAULT_URL = "https://api.openai.com"

    def complete(self, request: ModelRequest) -> ModelResponse:
        base = (self._config.base_url or self.DEFAULT_URL).rstrip("/")
        data = self._post(
            f"{base}/v1/chat/completions",
            {"authorization": f"Bearer {self._config.api_key}"},
            {
                "model": self._config.model,
                ("max_tokens" if self._config.compat else "max_completion_tokens"): request.max_output_tokens,
                **({"reasoning_effort": self._config.effort} if self._config.effort != "off" and not self._config.compat else {}),
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
            },
        )
        try:
            text = data["choices"][0]["message"].get("content") or ""
            u = data["usage"]
            cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
            return self._response(text, u["prompt_tokens"], u["completion_tokens"], cached)
        except (KeyError, IndexError, TypeError):
            raise ProviderError("OpenAI yanıtı beklenen biçimde değil") from None


class GeminiClient(_BaseClient):
    DEFAULT_URL = "https://generativelanguage.googleapis.com"

    def complete(self, request: ModelRequest) -> ModelResponse:
        base = (self._config.base_url or self.DEFAULT_URL).rstrip("/")
        data = self._post(
            f"{base}/v1beta/models/{self._config.model}:generateContent",
            {"x-goog-api-key": self._config.api_key},
            {
                "systemInstruction": {"parts": [{"text": request.system}]},
                "contents": [{"role": "user", "parts": [{"text": request.user}]}],
                "generationConfig": {
                    "maxOutputTokens": request.max_output_tokens + _BUDGET.get(self._config.effort, 0),
                    **({"thinkingConfig": {"thinkingBudget": _BUDGET[self._config.effort]}} if self._config.effort in _BUDGET
                       else {"thinkingConfig": {"thinkingBudget": 0}}
                       if self._config.disable_thinking and "flash" in self._config.model.lower() else {}),
                },
            },
        )
        try:
            parts = (data["candidates"][0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            u = data["usageMetadata"]
            # Düşünme token'ları çıktı gibi faturalanır.
            output = (u.get("candidatesTokenCount", 0) or 0) + (u.get("thoughtsTokenCount", 0) or 0)
            return self._response(text, u["promptTokenCount"], output, u.get("cachedContentTokenCount", 0) or 0)
        except (KeyError, IndexError, TypeError):
            raise ProviderError("Gemini yanıtı beklenen biçimde değil") from None


@dataclass(frozen=True)
class ProviderInfo:
    id: str
    label: str
    default_model: str  # panelde ön dolu gelir, kullanıcı değiştirebilir
    factory: Callable[..., ModelClient] = field(repr=False)
    base_url: str | None = None  # sağlayıcının sabit adresi (OpenAI uyumlu üçüncü taraflar için)
    custom_url: bool = False  # adresi kullanıcı yazar ("OpenAI uyumlu diğer")
    effort: bool = True  # efor ayarı bu sağlayıcıda anlamlı mı
    hint: str = ""  # panelde model adının yanında gösterilen örnekler


_REGISTRY: dict[str, ProviderInfo] = {
    "anthropic": ProviderInfo("anthropic", "Anthropic (Claude)", "claude-haiku-5-5", AnthropicClient,
                              hint="claude-haiku-5-5, claude-sonnet-5-6, claude-opus-5-6"),
    "openai": ProviderInfo("openai", "OpenAI", "gpt-4.1-mini", OpenAIClient, hint="gpt-6-luna, gpt-6.2-sol, gpt-4.1-mini"),
    "gemini": ProviderInfo("gemini", "Google (Gemini)", "gemini-4-hydrogen", GeminiClient,
                           hint="gemini-4-hydrogen, gemini-4-neon, gemini-4-carbon"),
    "groq": ProviderInfo("groq", "Groq", "openai/gpt-oss-20b", OpenAIClient, base_url="https://api.groq.com/openai",
                         effort=False, hint="openai/gpt-oss-20b, openai/gpt-oss-120b"),
    "deepseek": ProviderInfo("deepseek", "DeepSeek", "deepseek-v4-flash", OpenAIClient, base_url="https://api.deepseek.com",
                             effort=False, hint="deepseek-v4-flash, deepseek-v4-pro"),
    "custom": ProviderInfo("custom", "Diğer (OpenAI uyumlu)", "model-adi", OpenAIClient, custom_url=True, effort=False,
                           hint="Together, Mistral, OpenRouter, Ollama"),
}


def available_providers() -> list[ProviderInfo]:
    """Panelin sağlayıcı seçim listesi."""
    return list(_REGISTRY.values())


def make_client(config: ProviderConfig, transport: Transport | None = None) -> ModelClient:
    try:
        info = _REGISTRY[config.provider]
    except KeyError:
        known = ", ".join(_REGISTRY)
        raise ValueError(f"bilinmeyen sağlayıcı: {config.provider!r} (seçenekler: {known})") from None
    if info.base_url or info.custom_url:  # OpenAI uyumlu üçüncü taraf: sabit/özel adres, farklı belirteç adı
        config = replace(config, base_url=config.base_url or info.base_url, compat=True)
    return info.factory(config, transport)


def check_connection(client: ModelClient) -> tuple[bool, str]:
    """Panelin "Bağlantıyı dene" düğmesi: çok küçük bir istek atar, anahtar ve model çalışıyor mu."""
    try:
        client.complete(ModelRequest("baglanti_testi", "Yalnızca OK yaz.", "test", max_output_tokens=16))
    except ProviderError as exc:
        return False, str(exc)
    return True, "Bağlantı çalışıyor."


class LayeredClient:
    """Katmana (`request.layer`) göre ayrı model ve efor kullanan istemci. Tanımsız katman varsayılanı kullanır."""

    def __init__(self, default: ModelClient, layers: dict[str, ModelClient]) -> None:
        self._default = default
        self._layers = layers

    def complete(self, request: ModelRequest) -> ModelResponse:
        return self._layers.get(request.layer, self._default).complete(request)
