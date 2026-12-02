"""Direct Sarvam AI Bulbul text-to-speech client owned by the GAIA backend."""

from __future__ import annotations

import base64
import binascii

import httpx

from .config import Settings, get_settings

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
TTS_LANG_CODES: dict[str, str] = {
    "en": "en-IN",
    "hi": "hi-IN",
    "mr": "mr-IN",
    "ta": "ta-IN",
    "kn": "kn-IN",
}
_MAX_TTS_CHARS = 2400


class TTSError(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def clip_narration_text(text: str, limit: int = _MAX_TTS_CHARS) -> str:
    cleaned = " ".join(text.split()).strip()
    if len(cleaned) <= limit:
        return cleaned
    cut = cleaned[:limit].rsplit(" ", 1)[0].strip()
    return cut or cleaned[:limit]


class SarvamTTS:
    """Sync wrapper around Sarvam Bulbul `/text-to-speech` returning WAV audio bytes."""

    def __init__(
        self,
        api_key: str,
        model: str = "bulbul:v3",
        speaker: str = "shubh",
        client: httpx.Client | None = None,
    ):
        self._api_key = api_key.strip()
        self.model = (model or "bulbul:v3").strip()
        self.speaker = (speaker or "shubh").strip()
        self._client = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=5.0))

    @classmethod
    def from_settings(cls, s: Settings, client: httpx.Client | None = None) -> "SarvamTTS | None":
        key = (s.sarvam_api_key or "").strip()
        if not key:
            return None
        return cls(key, model=s.tts_model, speaker=s.tts_speaker, client=client)

    def synthesize(self, text: str, language: str = "en") -> bytes:
        clipped = clip_narration_text(text)
        if not clipped:
            raise TTSError("tts_empty_text")
        payload = {
            "text": clipped,
            "target_language_code": TTS_LANG_CODES.get(language, "en-IN"),
            "model": self.model,
            "speaker": self.speaker,
        }
        try:
            r = self._client.post(
                SARVAM_TTS_URL,
                headers={"api-subscription-key": self._api_key},
                json=payload,
            )
        except httpx.TimeoutException as exc:
            raise TTSError("tts_timeout") from exc
        except httpx.HTTPError as exc:
            raise TTSError("tts_unreachable") from exc

        if r.status_code in (401, 403):
            raise TTSError("tts_auth_failed")
        if r.status_code >= 400:
            raise TTSError(f"tts_http_{r.status_code}")

        try:
            data = r.json()
        except ValueError as exc:
            raise TTSError("tts_invalid_response") from exc
        audios = data.get("audios") if isinstance(data, dict) else None
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise TTSError("tts_empty_audio")
        try:
            raw = base64.b64decode(audios[0], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise TTSError("tts_invalid_audio") from exc
        if not raw:
            raise TTSError("tts_empty_audio")
        return raw

    def health(self) -> dict:
        return {"configured": True, "available": True, "provider": "sarvam", "model": self.model}


_tts: SarvamTTS | None = None
_tts_key: tuple[str | None, str, str] | None = None


def get_tts(settings: Settings | None = None) -> SarvamTTS | None:
    global _tts, _tts_key
    s = settings or get_settings()
    key = ((s.sarvam_api_key or "").strip() or None, s.tts_model, s.tts_speaker)
    if _tts_key == key:
        return _tts
    _tts = SarvamTTS.from_settings(s)
    _tts_key = key
    return _tts


def set_tts(provider: SarvamTTS | None) -> None:
    """Test hook."""
    global _tts, _tts_key
    s = get_settings()
    _tts = provider
    _tts_key = ((s.sarvam_api_key or "").strip() or None, s.tts_model, s.tts_speaker)


def reset_tts() -> None:
    global _tts, _tts_key
    _tts, _tts_key = None, None
