"""Visual agronomy: image preparation/quality checks and the VLM call (Qwen3-VL via llama.cpp, OpenAI-compatible,
image as base64 data URL). Strict JSON with ONE self-repair attempt. Diagnoses are phrased as possibilities and the
self-reported confidence is only a rough, uncalibrated indicator."""

from __future__ import annotations

import base64
import io
import json
import re
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from ..llm.router import LLMRouter
from ..schemas import Visual

ISSUE_CATEGORIES = ("disease", "nutrient deficiency", "pest damage", "fungal", "bacterial", "viral",
                    "environmental stress", "physical damage", "abnormal coloration")
ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "MPO"}
Image.MAX_IMAGE_PIXELS = 50_000_000


class ImageRejected(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class PreparedImage:
    jpeg: bytes
    width: int
    height: int
    sharpness: float
    brightness: float
    quality: str  # good | fair | poor
    pil: Image.Image


def prepare_image(data: bytes, max_px: int = 1280) -> PreparedImage:
    if not data:
        raise ImageRejected("empty_image")
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        img.verify()
        img = Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError):
        raise ImageRejected("not_an_image") from None
    if fmt not in ALLOWED_FORMATS:
        raise ImageRejected("unsupported_format")
    try:
        img = ImageOps.exif_transpose(img).convert("RGB")
    except Exception:  # noqa: BLE001
        raise ImageRejected("not_an_image") from None
    w, h = img.size
    if min(w, h) < 64:
        raise ImageRejected("image_too_small")
    if max(w, h) > max_px:
        scale = max_px / max(w, h)
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        w, h = img.size
    gray = np.asarray(img.convert("L"), dtype=np.float64)
    lap = (-4 * gray[1:-1, 1:-1] + gray[:-2, 1:-1] + gray[2:, 1:-1] + gray[1:-1, :-2] + gray[1:-1, 2:])
    sharp = float(lap.var())
    bright = float(gray.mean())
    if sharp < 25 or bright < 40 or bright > 235:
        quality = "poor"
    elif sharp < 90 or min(w, h) < 200:
        quality = "fair"
    else:
        quality = "good"
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88)
    return PreparedImage(buf.getvalue(), w, h, round(sharp, 1), round(bright, 1), quality, img)


def data_url(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


SYSTEM = (
    "You are a careful plant-health assistant for smallholder farmers. Look ONLY at the photo. Describe what is "
    "visible; never claim certainty. Respond with ONE JSON object and nothing else."
)


def build_prompt(crop_hint: str | None, classifier_hint: str | None) -> str:
    parts = [
        "Analyse this crop photo and return JSON with exactly these keys:",
        '{"is_plant": bool, "plant": string|null, "health_status": "healthy"|"unhealthy"|"uncertain", '
        '"diagnosis": string|null (phrase as a POSSIBILITY, e.g. "Possible early blight"), '
        f'"issue_categories": [subset of {list(ISSUE_CATEGORIES)}], "evidence": [up to 4 OBSERVABLE visual facts], '
        '"assumptions": [inferences you made], "differential": [up to 3 other possibilities], '
        '"severity": "low"|"moderate"|"high"|"unknown", "confidence": number 0..1 (rough self-estimate), '
        '"image_quality": "good"|"fair"|"poor"}',
        "Rules: if the image is not a plant set is_plant=false and health_status=uncertain. Use 'uncertain' when "
        "evidence is weak or the photo is poor. Evidence must be visible facts only.",
    ]
    if crop_hint:
        parts.append(f"The farmer says the crop is: {crop_hint}. Treat this as a hint, verify visually.")
    if classifier_hint:
        parts.append(f"An image classifier suggests: {classifier_hint}. Treat as a hint only.")
    return "\n".join(parts)


def _extract_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        obj = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError("no json") from None
        obj = json.loads(m.group(0))
    if not isinstance(obj, dict):
        raise ValueError("not an object")
    return obj


def _list(v, n: int) -> list[str]:
    if not isinstance(v, list):
        return []
    return [str(x).strip() for x in v if str(x).strip()][:n]


_POSSIBILITY = re.compile(r"^(possible|possibly|may be|might be|likely|probable|could be|suspected)", re.I)


def normalise(obj: dict, heuristic_quality: str) -> Visual:
    """Coerce VLM output into the Visual schema and re-enforce the invariants in code."""
    health = str(obj.get("health_status", "uncertain")).lower()
    health = health if health in ("healthy", "unhealthy", "uncertain") else "uncertain"
    try:
        conf = float(obj.get("confidence", 0.0))
    except (TypeError, ValueError):
        conf = 0.0
    conf = max(0.0, min(1.0, conf))
    severity = str(obj.get("severity", "unknown")).lower()
    severity = severity if severity in ("low", "moderate", "high", "unknown") else "unknown"
    vq = str(obj.get("image_quality", "fair")).lower()
    quality = vq if vq in ("good", "fair", "poor") else "fair"
    order = {"good": 0, "fair": 1, "poor": 2}
    quality = max((quality, heuristic_quality), key=lambda q: order[q])
    is_plant = bool(obj.get("is_plant", True))
    diagnosis = (str(obj["diagnosis"]).strip() if obj.get("diagnosis") else None) or None
    assumptions = _list(obj.get("assumptions"), 4)
    claimed_healthy = health == "healthy"
    if claimed_healthy:
        diagnosis = None  # a healthy plant has no diagnosis, even if the photo later forces 'uncertain'
    if not is_plant:
        health, conf, diagnosis, severity = "uncertain", min(conf, 0.2), None, "unknown"
    if quality == "poor":
        if conf > 0.5:
            conf = 0.5
            assumptions.append("Photo quality is poor, so confidence was capped.")
        if health == "healthy":
            health = "uncertain"
    if health == "unhealthy" and diagnosis and not _POSSIBILITY.match(diagnosis):
        diagnosis = f"Possible {diagnosis[0].lower() + diagnosis[1:]}" if diagnosis else diagnosis
    cats = [c for c in _list(obj.get("issue_categories"), 4) if c.lower() in ISSUE_CATEGORIES]
    return Visual(is_plant=is_plant, plant=(str(obj["plant"]).strip() if obj.get("plant") else None),
                  health_status=health, diagnosis=diagnosis, issue_categories=[c.lower() for c in cats],
                  evidence=_list(obj.get("evidence"), 4), assumptions=assumptions, severity=severity,
                  confidence=round(conf, 2), image_quality=quality, differential=_list(obj.get("differential"), 3))


async def analyze(router: LLMRouter, prepared: PreparedImage, crop_hint: str | None,
                  classifier_hint: str | None) -> tuple[Visual, dict]:
    """Returns (Visual, route_meta). Raises LLMUnavailable if no vision-capable provider answers."""
    user = [{"type": "text", "text": build_prompt(crop_hint, classifier_hint)},
            {"type": "image_url", "image_url": {"url": data_url(prepared.jpeg)}}]
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    result, meta = await router.chat(messages, json_mode=True, vision=True, farm_data_used=False,
                                     temperature=0.1, max_tokens=900)
    try:
        return normalise(_extract_json(result.content), prepared.quality), meta.as_dict()
    except (ValueError, TypeError):
        pass
    # one self-repair attempt
    messages += [{"role": "assistant", "content": result.content[:1500]},
                 {"role": "user", "content": "That was not valid JSON for the requested schema. Reply with ONLY the "
                                             "JSON object, no prose."}]
    result2, meta2 = await router.chat(messages, json_mode=True, vision=True, farm_data_used=False,
                                       temperature=0.0, max_tokens=900)
    try:
        return normalise(_extract_json(result2.content), prepared.quality), {**meta2.as_dict(), "repaired": True}
    except (ValueError, TypeError):
        v = Visual(is_plant=True, health_status="uncertain", confidence=0.0, image_quality=prepared.quality,
                   assumptions=["The vision model returned an unreadable answer."])
        return v, {**meta2.as_dict(), "repaired": True, "parse_failed": True}
