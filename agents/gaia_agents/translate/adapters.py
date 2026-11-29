"""Pluggable translation adapters (azure | google | bhashini | gemini | qwen). Each is skipped when its keys are
absent; all errors are safe codes (no keys/URLs). Order and selection come from GAIA_TRANSLATE_PROVIDERS."""

from __future__ import annotations

import json
import re
from typing import Callable

import httpx

from ..config import Settings

LANG_NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi", "ta": "Tamil", "kn": "Kannada"}


class TranslationError(RuntimeError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Adapter:
    name = "base"

    def __init__(self, settings: Settings, client_factory: Callable[[], httpx.AsyncClient] | None = None):
        self.s = settings
        self._factory = client_factory

    def client(self, timeout: float = 25.0) -> httpx.AsyncClient:
        return self._factory() if self._factory else httpx.AsyncClient(timeout=timeout)

    def available(self) -> bool:
        raise NotImplementedError

    async def translate(self, texts: list[str], source: str, target: str) -> tuple[list[str], str | None]:
        raise NotImplementedError

    @staticmethod
    def _check(r: httpx.Response) -> None:
        if r.status_code in (401, 403):
            raise TranslationError("auth_error")
        if r.status_code == 429:
            raise TranslationError("rate_limited")
        if r.status_code >= 400:
            raise TranslationError("provider_error")


class AzureAdapter(Adapter):
    name = "azure"

    def available(self) -> bool:
        return bool(self.s.azure_translator_key)

    async def translate(self, texts, source, target):
        params = {"api-version": "3.0", "to": target, "textType": "plain"}
        if source and source != "auto":
            params["from"] = source
        headers = {"Ocp-Apim-Subscription-Key": self.s.azure_translator_key, "Content-Type": "application/json"}
        if self.s.azure_translator_region:
            headers["Ocp-Apim-Subscription-Region"] = self.s.azure_translator_region
        try:
            async with self.client() as c:
                r = await c.post("https://api.cognitive.microsofttranslator.com/translate", params=params,
                                 headers=headers, json=[{"Text": t} for t in texts])
            self._check(r)
            data = r.json()
            out = [d["translations"][0]["text"] for d in data]
            detected = (data[0].get("detectedLanguage") or {}).get("language") if data else None
        except httpx.HTTPError:
            raise TranslationError("connection_error") from None
        except (KeyError, IndexError, ValueError, TypeError):
            raise TranslationError("bad_response") from None
        return out, detected


class GoogleAdapter(Adapter):
    name = "google"

    def available(self) -> bool:
        return bool(self.s.google_translate_api_key)

    async def translate(self, texts, source, target):
        body = {"q": texts, "target": target, "format": "text"}
        if source and source != "auto":
            body["source"] = source
        try:
            async with self.client() as c:
                r = await c.post("https://translation.googleapis.com/language/translate/v2", json=body,
                                 headers={"X-goog-api-key": self.s.google_translate_api_key})
            self._check(r)
            tr = r.json()["data"]["translations"]
            out = [x["translatedText"] for x in tr]
            detected = tr[0].get("detectedSourceLanguage") if tr else None
        except httpx.HTTPError:
            raise TranslationError("connection_error") from None
        except (KeyError, IndexError, ValueError, TypeError):
            raise TranslationError("bad_response") from None
        return out, detected


class BhashiniAdapter(Adapter):
    """Bhashini (Government of India) pipeline API: getModelsPipeline -> callbackUrl inference.
    Written from the public docs; NOT verified against the live service (needs registration)."""

    name = "bhashini"
    CONFIG_URL = "https://meity-auth.ulcacontrib.org/ulca/apis/v0/model/getModelsPipeline"
    PIPELINE_ID = "64392f96daac500b55c543cd"

    def available(self) -> bool:
        return bool(self.s.bhashini_user_id and self.s.bhashini_api_key)

    async def translate(self, texts, source, target):
        if not source or source == "auto":
            raise TranslationError("source_language_required")
        lang = {"language": {"sourceLanguage": source, "targetLanguage": target}}
        try:
            async with self.client(30.0) as c:
                cfg = await c.post(self.CONFIG_URL, headers={"userID": self.s.bhashini_user_id,
                                                              "ulcaApiKey": self.s.bhashini_api_key},
                                   json={"pipelineTasks": [{"taskType": "translation", "config": lang}],
                                         "pipelineRequestConfig": {"pipelineId": self.PIPELINE_ID}})
                self._check(cfg)
                j = cfg.json()
                ep = j["pipelineInferenceAPIEndPoint"]
                key = ep["inferenceApiKey"]
                service_id = j["pipelineResponseConfig"][0]["config"][0]["serviceId"]
                out = []
                for t in texts:
                    r = await c.post(ep["callbackUrl"], headers={key["name"]: key["value"]},
                                     json={"pipelineTasks": [{"taskType": "translation",
                                                              "config": {**lang, "serviceId": service_id}}],
                                           "inputData": {"input": [{"source": t}]}})
                    self._check(r)
                    out.append(r.json()["pipelineResponse"][0]["output"][0]["target"])
        except httpx.HTTPError:
            raise TranslationError("connection_error") from None
        except (KeyError, IndexError, ValueError, TypeError):
            raise TranslationError("bad_response") from None
        return out, source


def _prompt(texts: list[str], source: str, target: str) -> str:
    src = LANG_NAMES.get(source, "the source language (auto-detect it)")
    return (
        f"You are a careful agricultural translator. Translate each string in the JSON array below from {src} to "
        f"{LANG_NAMES.get(target, target)}. Keep every token such as ⟦1⟧ EXACTLY unchanged and in place. Keep proper "
        f"names, crop and chemical names as written. Do not add notes. Respond with ONLY a JSON object "
        f'{{"translations": [...]}} having exactly {len(texts)} strings in the same order.\n\n'
        f"{json.dumps(texts, ensure_ascii=False)}"
    )


def _parse_llm_json(text: str, n: int) -> list[str]:
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    try:
        obj = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise TranslationError("bad_response") from None
        try:
            obj = json.loads(m.group(0))
        except ValueError:
            raise TranslationError("bad_response") from None
    arr = obj.get("translations") if isinstance(obj, dict) else obj
    if not isinstance(arr, list) or len(arr) != n or not all(isinstance(x, str) for x in arr):
        raise TranslationError("bad_response")
    return arr


class GeminiAdapter(Adapter):
    name = "gemini"

    def available(self) -> bool:
        return bool(self.s.gemini_api_key and self.s.gemini_model)

    async def translate(self, texts, source, target):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.s.gemini_model}:generateContent"
        body = {"contents": [{"parts": [{"text": _prompt(texts, source, target)}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
        try:
            async with self.client(40.0) as c:
                r = await c.post(url, json=body, headers={"x-goog-api-key": self.s.gemini_api_key})
            self._check(r)
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        except httpx.HTTPError:
            raise TranslationError("connection_error") from None
        except (KeyError, IndexError, ValueError, TypeError):
            raise TranslationError("bad_response") from None
        return _parse_llm_json(raw, len(texts)), None


class QwenAdapter(Adapter):
    """Translate with the local llama.cpp model (decent for Hindi/Marathi, weaker for Tamil/Kannada)."""

    name = "qwen"

    def available(self) -> bool:
        return bool(self.s.llm_primary_base_url) and self.s.llm_router_mode != "fallback_only"

    async def translate(self, texts, source, target):
        url = self.s.llm_primary_base_url.rstrip("/") + "/chat/completions"
        body = {"model": self.s.llm_primary_model, "temperature": 0, "max_tokens": 1500,
                "messages": [{"role": "user", "content": _prompt(texts, source, target)}],
                "response_format": {"type": "json_object"}}
        try:
            async with self.client(90.0) as c:
                r = await c.post(url, json=body, headers={"Authorization": f"Bearer {self.s.llm_primary_api_key}"})
            self._check(r)
            raw = r.json()["choices"][0]["message"]["content"]
        except httpx.HTTPError:
            raise TranslationError("connection_error") from None
        except (KeyError, IndexError, ValueError, TypeError):
            raise TranslationError("bad_response") from None
        raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
        return _parse_llm_json(raw, len(texts)), None


ADAPTERS = {"azure": AzureAdapter, "google": GoogleAdapter, "bhashini": BhashiniAdapter, "gemini": GeminiAdapter,
            "qwen": QwenAdapter}


def build_adapters(settings: Settings, client_factory=None) -> dict[str, Adapter]:
    return {name: cls(settings, client_factory) for name, cls in ADAPTERS.items()}
