import json

import pytest

from posta.model_client import ModelRequest
from posta.providers import (
    AnthropicClient,
    GeminiClient,
    OpenAIClient,
    ProviderConfig,
    ProviderError,
    available_providers,
    check_connection,
    make_client,
)

KEY = "sk-GIZLI-ANAHTAR-123"
REQ = ModelRequest("anlama", "sistem talimatı", "kullanıcı metni", max_output_tokens=321)


class Fake:
    """Ağ yerine geçer: gelen isteği saklar, hazır yanıt döner."""

    def __init__(self, status=200, body=None, raw=None):
        self.status, self.body, self.raw = status, body, raw
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        self.calls.append((url, headers, json.loads(body), timeout))
        raw = self.raw if self.raw is not None else json.dumps(self.body).encode()
        return self.status, raw


def cfg(provider, model="m1", **kw):
    return ProviderConfig(provider, model, KEY, **kw)


ANTHROPIC_OK = {
    "content": [{"type": "text", "text": '{"a": 1}'}],
    "usage": {"input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 600, "cache_creation_input_tokens": 50},
}
OPENAI_OK = {
    "choices": [{"message": {"content": "merhaba"}}],
    "usage": {"prompt_tokens": 700, "completion_tokens": 30, "prompt_tokens_details": {"cached_tokens": 512}},
}
GEMINI_OK = {
    "candidates": [{"content": {"parts": [{"text": "iyi"}, {"text": "gün"}]}}],
    "usageMetadata": {"promptTokenCount": 400, "candidatesTokenCount": 10, "thoughtsTokenCount": 90,
                      "cachedContentTokenCount": 128},
}


# --- Anthropic ---------------------------------------------------------------


def test_anthropic_request_shape():
    fake = Fake(body=ANTHROPIC_OK)
    AnthropicClient(cfg("anthropic", timeout=7), fake).complete(REQ)
    url, headers, body, timeout = fake.calls[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert headers["x-api-key"] == KEY and headers["anthropic-version"] == "2023-06-01"
    assert body["model"] == "m1" and body["max_tokens"] == 321
    assert body["system"][0]["text"] == "sistem talimatı"
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["messages"] == [{"role": "user", "content": "kullanıcı metni"}]
    assert timeout == 7


def test_anthropic_response_and_tokens():
    r = AnthropicClient(cfg("anthropic"), Fake(body=ANTHROPIC_OK)).complete(REQ)
    assert r.text == '{"a": 1}' and r.model == "m1"
    assert r.input_tokens == 100 + 600 + 50  # toplam girdi
    assert r.cached_input_tokens == 600 and r.output_tokens == 20


def test_anthropic_ignores_non_text_blocks():
    body = {"content": [{"type": "thinking", "thinking": "..."}, {"type": "text", "text": "x"}],
            "usage": {"input_tokens": 1, "output_tokens": 1}}
    assert AnthropicClient(cfg("anthropic"), Fake(body=body)).complete(REQ).text == "x"


def test_base_url_override():
    fake = Fake(body=ANTHROPIC_OK)
    AnthropicClient(cfg("anthropic", base_url="https://vekil.example/"), fake).complete(REQ)
    assert fake.calls[0][0] == "https://vekil.example/v1/messages"


# --- OpenAI ------------------------------------------------------------------


def test_openai_request_and_response():
    fake = Fake(body=OPENAI_OK)
    r = OpenAIClient(cfg("openai"), fake).complete(REQ)
    url, headers, body, _ = fake.calls[0]
    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["authorization"] == f"Bearer {KEY}"
    assert body["max_completion_tokens"] == 321
    assert body["messages"][0] == {"role": "system", "content": "sistem talimatı"}
    assert (r.text, r.input_tokens, r.output_tokens, r.cached_input_tokens) == ("merhaba", 700, 30, 512)


def test_openai_null_content_becomes_empty_text():
    body = {"choices": [{"message": {"content": None}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    assert OpenAIClient(cfg("openai"), Fake(body=body)).complete(REQ).text == ""


# --- Gemini ------------------------------------------------------------------


def test_gemini_request_and_response():
    fake = Fake(body=GEMINI_OK)
    r = GeminiClient(cfg("gemini", "gemini-x"), fake).complete(REQ)
    url, headers, body, _ = fake.calls[0]
    assert url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-x:generateContent"
    assert headers["x-goog-api-key"] == KEY and KEY not in url  # anahtar adreste değil
    assert body["systemInstruction"]["parts"][0]["text"] == "sistem talimatı"
    assert body["generationConfig"]["maxOutputTokens"] == 321
    assert r.text == "iyigün"
    assert r.output_tokens == 100  # aday + düşünme token'ları
    assert r.input_tokens == 400 and r.cached_input_tokens == 128


def test_gemini_skips_thought_parts():
    body = {"candidates": [{"content": {"parts": [{"text": "düşünce", "thought": True}, {"text": "cevap"}]}}],
            "usageMetadata": {"promptTokenCount": 1}}
    assert GeminiClient(cfg("gemini"), Fake(body=body)).complete(REQ).text == "cevap"


def test_gemini_blocked_response_is_provider_error():
    body = {"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {"promptTokenCount": 1}}
    with pytest.raises(ProviderError):
        GeminiClient(cfg("gemini"), Fake(body=body)).complete(REQ)


# --- hatalar -------------------------------------------------------------------


@pytest.mark.parametrize("status,retryable", [(400, False), (401, False), (403, False), (404, False),
                                              (408, True), (429, True), (500, True), (503, True), (529, True)])
@pytest.mark.parametrize("cls,name", [(AnthropicClient, "anthropic"), (OpenAIClient, "openai"), (GeminiClient, "gemini")])
def test_http_errors_are_classified(cls, name, status, retryable):
    fake = Fake(status=status, body={"error": {"message": "bir sorun var"}})
    with pytest.raises(ProviderError) as exc:
        cls(cfg(name), fake).complete(REQ)
    assert exc.value.status == status and exc.value.retryable is retryable
    assert "bir sorun var" in str(exc.value)


def test_error_message_never_contains_key_even_if_provider_echoes_it():
    fake = Fake(status=401, body={"error": {"message": f"Incorrect API key provided: {KEY}"}})
    with pytest.raises(ProviderError) as exc:
        OpenAIClient(cfg("openai"), fake).complete(REQ)
    assert KEY not in str(exc.value)


def test_non_json_error_body():
    with pytest.raises(ProviderError) as exc:
        AnthropicClient(cfg("anthropic"), Fake(status=502, raw=b"<html>bad gateway</html>")).complete(REQ)
    assert exc.value.retryable and "502" in str(exc.value)


def test_non_json_success_body():
    with pytest.raises(ProviderError):
        AnthropicClient(cfg("anthropic"), Fake(raw=b"ok")).complete(REQ)


@pytest.mark.parametrize("cls,name", [(AnthropicClient, "anthropic"), (OpenAIClient, "openai"), (GeminiClient, "gemini")])
def test_unexpected_shape_is_provider_error(cls, name):
    with pytest.raises(ProviderError):
        cls(cfg(name), Fake(body={"beklenmeyen": 1})).complete(REQ)


def test_network_error_from_transport_is_retryable():
    def boom(*a):
        raise ProviderError("ağ hatası: URLError", retryable=True)

    with pytest.raises(ProviderError) as exc:
        AnthropicClient(cfg("anthropic"), boom).complete(REQ)
    assert exc.value.retryable


# --- yapılandırma ve kayıt -----------------------------------------------------


def test_key_never_in_repr():
    c = cfg("anthropic")
    assert KEY not in repr(c) and KEY not in str(c)


def test_empty_key_or_model_rejected():
    with pytest.raises(ValueError):
        ProviderConfig("openai", "m", "  ")
    with pytest.raises(ValueError):
        ProviderConfig("openai", " ", "k")


def test_make_client_by_provider():
    assert isinstance(make_client(cfg("anthropic")), AnthropicClient)
    assert isinstance(make_client(cfg("openai")), OpenAIClient)
    assert isinstance(make_client(cfg("gemini")), GeminiClient)


def test_unknown_provider_rejected():
    with pytest.raises(ValueError, match="bilinmeyen sağlayıcı"):
        make_client(cfg("baska"))


def test_available_providers_for_panel():
    ids = [p.id for p in available_providers()]
    assert ids == ["anthropic", "openai", "gemini", "groq", "deepseek", "custom"]
    assert all(p.label and p.default_model for p in available_providers())


def test_client_satisfies_pipeline_via_make_client_and_metering():
    from decimal import Decimal
    from posta.model_client import MeteredClient, Pricing, UsageLog

    log = UsageLog()
    client = MeteredClient(make_client(cfg("anthropic"), Fake(body=ANTHROPIC_OK)), log, {"m1": Pricing(Decimal(1), Decimal(5))})
    client.complete(REQ)
    assert log.totals().unpriced_calls == 0  # yanıttaki model adı yapılandırmadakiyle aynı


# --- bağlantı testi --------------------------------------------------------------


def test_check_connection_ok():
    ok, msg = check_connection(make_client(cfg("anthropic"), Fake(body=ANTHROPIC_OK)))
    assert ok


def test_check_connection_bad_key():
    fake = Fake(status=401, body={"error": {"message": "invalid x-api-key"}})
    ok, msg = check_connection(make_client(cfg("anthropic"), fake))
    assert not ok and "401" in msg and KEY not in msg


def test_thinking_disabled_by_default_for_anthropic():
    fake = Fake(200, ANTHROPIC_OK)
    make_client(cfg("anthropic", "claude-haiku-5-5"), fake).complete(REQ)
    assert fake.calls[0][2]["thinking"] == {"type": "disabled"}


def test_thinking_disabled_for_gemini_flash_only():
    fake = Fake(200, GEMINI_OK)
    make_client(cfg("gemini", "gemini-2.5-flash"), fake).complete(REQ)
    assert fake.calls[0][2]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    fake = Fake(200, GEMINI_OK)
    make_client(cfg("gemini", "gemini-2.5-pro"), fake).complete(REQ)
    assert "thinkingConfig" not in fake.calls[0][2]["generationConfig"]


def test_thinking_setting_can_be_left_alone():
    fake = Fake(200, ANTHROPIC_OK)
    make_client(cfg("anthropic", disable_thinking=False), fake).complete(REQ)
    assert "thinking" not in fake.calls[0][2]


# --- efor, OpenAI uyumlu sağlayıcılar, katmanlı istemci ---------------------------


def test_anthropic_effort_uses_output_config_and_leaves_room_for_thinking():
    fake = Fake(200, ANTHROPIC_OK)
    make_client(cfg("anthropic", "claude-haiku-5-5", effort="medium"), fake).complete(REQ)
    _, headers, body, _ = fake.calls[0]
    assert body["output_config"] == {"effort": "medium"} and "thinking" not in body
    assert body["max_tokens"] == 321 + 2048 and headers["anthropic-version"] == "2026-10-21"


@pytest.mark.parametrize("model", ["claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6", "claude-fable-5-2"])
def test_anthropic_always_thinking_models_never_get_disabled(model):
    fake = Fake(200, ANTHROPIC_OK)
    make_client(cfg("anthropic", model), fake).complete(REQ)  # efor kapalı = model varsayılanı
    body = fake.calls[0][2]
    assert "thinking" not in body and "output_config" not in body and body["max_tokens"] > 321


def test_anthropic_sonnet_5_5_uses_between_tools_to_turn_thinking_off():
    fake = Fake(200, ANTHROPIC_OK)
    make_client(cfg("anthropic", "claude-sonnet-5-5"), fake).complete(REQ)
    assert fake.calls[0][2]["thinking"] == {"type": "between_tools"}
    assert fake.calls[0][1]["anthropic-version"] == "2026-10-21"


def test_anthropic_xhigh_effort_never_sends_thinking_off():
    fake = Fake(200, ANTHROPIC_OK)
    make_client(cfg("anthropic", "claude-haiku-5-5", effort="xhigh"), fake).complete(REQ)
    body = fake.calls[0][2]
    assert body["output_config"] == {"effort": "xhigh"} and "thinking" not in body


def test_effort_sets_openai_reasoning_effort_only_when_on():
    fake = Fake(200, OPENAI_OK)
    make_client(cfg("openai", effort="high"), fake).complete(REQ)
    assert fake.calls[0][2]["reasoning_effort"] == "high"
    fake = Fake(200, OPENAI_OK)
    make_client(cfg("openai"), fake).complete(REQ)
    assert "reasoning_effort" not in fake.calls[0][2]


def test_effort_sets_gemini_thinking_budget():
    fake = Fake(200, GEMINI_OK)
    make_client(cfg("gemini", "gemini-2.5-pro", effort="low"), fake).complete(REQ)
    g = fake.calls[0][2]["generationConfig"]
    assert g["thinkingConfig"] == {"thinkingBudget": 1024} and g["maxOutputTokens"] == 321 + 1024


def test_invalid_effort_rejected():
    with pytest.raises(ValueError):
        cfg("anthropic", effort="turbo")


@pytest.mark.parametrize("provider,url", [("groq", "https://api.groq.com/openai/v1/chat/completions"),
                                          ("deepseek", "https://api.deepseek.com/v1/chat/completions")])
def test_openai_compatible_providers_use_own_address_and_max_tokens(provider, url):
    fake = Fake(200, OPENAI_OK)
    make_client(cfg(provider, "x", effort="high"), fake).complete(REQ)
    call_url, headers, body, _ = fake.calls[0]
    assert call_url == url and headers["authorization"] == f"Bearer {KEY}"
    assert body["max_tokens"] == 321 and "max_completion_tokens" not in body and "reasoning_effort" not in body


def test_custom_provider_uses_given_address():
    fake = Fake(200, OPENAI_OK)
    make_client(cfg("custom", "llama3", base_url="http://localhost:11434"), fake).complete(REQ)
    assert fake.calls[0][0] == "http://localhost:11434/v1/chat/completions"


def test_layered_client_routes_by_layer():
    from posta.providers import LayeredClient

    seen = []

    class C:
        def __init__(self, name):
            self.name = name

        def complete(self, request):
            seen.append((self.name, request.layer))

    client = LayeredClient(C("varsayilan"), {"cila": C("cila-modeli")})
    client.complete(ModelRequest("anlama", "s", "u"))
    client.complete(ModelRequest("cila", "s", "u"))
    assert seen == [("varsayilan", "anlama"), ("cila-modeli", "cila")]
