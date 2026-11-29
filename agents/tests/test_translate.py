import json

import httpx
import pytest

from gaia_agents.translate.adapters import AzureAdapter, GeminiAdapter, GoogleAdapter, QwenAdapter, TranslationError, build_adapters
from gaia_agents.translate.detect import detect
from gaia_agents.translate.placeholders import protect, restore
from gaia_agents.translate.service import TranslationService

from .conftest import make_settings, mock_client_factory


# ------------------------------------------------------------------ detection
@pytest.mark.parametrize("text,profile,lang,english", [
    ("What was my average soil moisture yesterday?", "en", "en", True),
    ("What was my average soil moisture yesterday?", "hi", "en", True),
    ("कल मिट्टी की नमी कितनी थी?", "hi", "hi", False),
    ("काल मातीतील ओलावा किती होता?", "mr", "mr", False),
    ("நேற்று மண் ஈரப்பதம் என்ன?", "ta", "ta", False),
    ("ನಿನ್ನೆ ಮಣ್ಣಿನ ತೇವಾಂಶ ಎಷ್ಟು?", "kn", "kn", False),
    ("12345", "hi", "en", True),
])
def test_detect(text, profile, lang, english):
    d = detect(text, profile)
    assert d.lang == lang and d.is_english is english


def test_devanagari_uses_profile_language_and_defaults_to_hindi():
    assert detect("कल की नमी", "mr").lang == "mr"
    assert detect("कल की नमी", "ta").lang == "hi"


def test_romanized_non_english_is_unknown_for_non_english_profile():
    d = detect("mitti ki nami kal kitni thi", "hi")
    assert d.lang is None and d.is_english is False
    assert detect("mitti ki nami kal kitni thi", "en").is_english is True  # profile en: pass through


# ------------------------------------------------------------------ placeholders
def test_protect_numbers_units_hardware_and_terms():
    text = "Humidity is 65.8% and MQ6 reads 212 ADC; spray Mancozeb on tomato at 28 °C."
    p = protect(text, ["Mancozeb", "tomato"])
    for tok in ("65.8%", "MQ6", "212 ADC", "Mancozeb", "tomato", "28 °C"):
        assert tok not in p.text and tok in p.mapping.values()
    r = restore(p.text, p.mapping)
    assert r.ok and r.text == text


def test_restore_rejects_missing_duplicated_or_unknown_markers():
    p = protect("Value 40 and 41.", [])
    assert p.mapping == {1: "40", 2: "41"}
    assert restore("only ⟦1⟧ here", p.mapping).ok is False  # ⟦2⟧ lost
    assert restore("⟦1⟧ ⟦1⟧ ⟦2⟧", p.mapping).ok is False  # duplicated
    assert restore("⟦1⟧ ⟦2⟧ ⟦9⟧", p.mapping).ok is False  # invented
    assert restore("x ⟦ 1 ⟧ y [[2]]", p.mapping).text == "x 40 y 41"  # tolerant of spacing / bracket mangling


# ------------------------------------------------------------------ adapters (stub HTTP)
def _azure_handler(request: httpx.Request) -> httpx.Response:
    assert request.headers["Ocp-Apim-Subscription-Key"] == "az-key"
    body = json.loads(request.content)
    return httpx.Response(200, json=[{"detectedLanguage": {"language": "hi"}, "translations": [{"text": f"EN:{b['Text']}", "to": "en"}]}
                                      for b in body])


async def test_azure_adapter_parses_response():
    s = make_settings(azure_translator_key="az-key", azure_translator_region="centralindia")
    ad = AzureAdapter(s, mock_client_factory(_azure_handler))
    out, det = await ad.translate(["नमस्ते"], "auto", "en")
    assert out == ["EN:नमस्ते"] and det == "hi"


async def test_google_adapter_parses_response():
    def h(req):
        assert req.headers["X-goog-api-key"] == "g-key"
        return httpx.Response(200, json={"data": {"translations": [{"translatedText": "hello", "detectedSourceLanguage": "mr"}]}})

    ad = GoogleAdapter(make_settings(google_translate_api_key="g-key"), mock_client_factory(h))
    assert await ad.translate(["नमस्कार"], "mr", "en") == (["hello"], "mr")


async def test_gemini_and_qwen_llm_adapters_parse_json():
    def gem(req):
        assert req.headers["x-goog-api-key"] == "gk" and "key=" not in str(req.url)  # key never in URL
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"translations": ["a", "b"]}'}]}}]})

    s = make_settings(gemini_api_key="gk", gemini_model="some-model")
    assert (await GeminiAdapter(s, mock_client_factory(gem)).translate(["x", "y"], "en", "hi"))[0] == ["a", "b"]

    def qw(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": '<think>hm</think>{"translations": ["z"]}'}}]})

    assert (await QwenAdapter(make_settings(), mock_client_factory(qw)).translate(["x"], "en", "ta"))[0] == ["z"]


async def test_adapter_errors_are_safe_codes():
    ad = AzureAdapter(make_settings(azure_translator_key="SECRET-KEY"), mock_client_factory(lambda r: httpx.Response(401)))
    with pytest.raises(TranslationError) as ei:
        await ad.translate(["x"], "hi", "en")
    assert ei.value.code == "auth_error" and "SECRET" not in str(ei.value)
    bad = GeminiAdapter(make_settings(gemini_api_key="k", gemini_model="m"),
                        mock_client_factory(lambda r: httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]})))
    with pytest.raises(TranslationError):
        await bad.translate(["x"], "en", "hi")


def test_providers_without_keys_are_skipped_and_order_respected():
    s = make_settings(translate_providers="gemini, azure,qwen,nonsense")
    assert s.translate_providers == ["gemini", "azure", "qwen"]
    svc = TranslationService(s)
    assert [a.name for a in svc.chain()] == ["qwen"]  # gemini/azure lack keys -> skipped
    s2 = make_settings(translate_providers="gemini,azure", gemini_api_key="k", gemini_model="m", azure_translator_key="a")
    assert [a.name for a in TranslationService(s2).chain()] == ["gemini", "azure"]
    assert TranslationService(make_settings()).available is False


# ------------------------------------------------------------------ service pipeline
class StubAdapter:
    def __init__(self, name, fn, available=True):
        self.name, self.fn, self._a, self.calls = name, fn, available, 0

    def available(self):
        return self._a

    async def translate(self, texts, source, target):
        self.calls += 1
        r = self.fn(texts, source, target)
        if isinstance(r, Exception):
            raise r
        return r, None


def _svc(*adapters, providers=None):
    names = providers or [a.name for a in adapters]
    s = make_settings(translate_providers=",".join(names))
    return TranslationService(s, adapters={a.name: a for a in adapters})


async def test_english_passes_through_without_calling_provider():
    a = StubAdapter("azure", lambda *x: pytest.fail("must not be called"))
    out, info = await _svc(a).to_english("How is my soil moisture?", "hi")
    assert out == "How is my soil moisture?" and info["source_lang"] == "en" and not info["translated_in"] and a.calls == 0


async def test_non_english_translated_to_english():
    a = StubAdapter("azure", lambda texts, s, t: [f"EN({s}):" + x for x in texts])
    out, info = await _svc(a).to_english("कल की नमी कितनी थी 40", "hi")
    assert out.startswith("EN(hi):") and "40" in out and info["translated_in"] and info["provider"] == "azure"


async def test_numbers_survive_roundtrip_with_placeholders():
    seen = {}

    def fn(texts, s, t):
        seen["sent"] = texts[0]
        return [texts[0].replace("The value is", "मान है")]

    a = StubAdapter("azure", fn)
    out, info = await _svc(a).from_english(["The value is 40.7% at MQ6."], "hi")
    assert "40.7" not in seen["sent"] and "MQ6" not in seen["sent"]  # never sent to the provider
    assert out == ["मान है 40.7% at MQ6."] and info["translated_out"]


async def test_lost_placeholder_falls_back_to_next_provider_then_english():
    bad = StubAdapter("azure", lambda texts, s, t: ["drops every marker" for _ in texts])
    good = StubAdapter("google", lambda texts, s, t: [x + " ok" for x in texts])
    out, info = await _svc(bad, good).from_english(["Soil is 40 percent."], "hi")
    assert out == ["Soil is 40 percent. ok"] and info["provider"] == "google" and bad.calls == 1

    out2, info2 = await _svc(bad).from_english(["Soil is 40 percent."], "hi")
    assert out2 == ["Soil is 40 percent."] and info2["warning"] == "translation_unavailable"


async def test_provider_error_falls_back_and_cache_avoids_second_call():
    err = StubAdapter("azure", lambda *x: TranslationError("rate_limited"))
    ok = StubAdapter("google", lambda texts, s, t: ["T:" + x for x in texts])
    svc = _svc(err, ok)
    assert (await svc.from_english(["Hello farmer"], "ta"))[0] == ["T:Hello farmer"]
    assert (await svc.from_english(["Hello farmer"], "ta"))[0] == ["T:Hello farmer"]
    assert ok.calls == 1  # second answer served from the TTL cache


async def test_no_providers_returns_original_with_warning():
    out, info = await TranslationService(make_settings(), adapters={}).from_english(["Hello"], "kn")
    assert out == ["Hello"] and info["warning"] == "translation_unavailable"
    text, info2 = await TranslationService(make_settings(), adapters={}).to_english("நேற்று மழை", "ta")
    assert text == "நேற்று மழை" and info2["warning"] == "translation_unavailable"
