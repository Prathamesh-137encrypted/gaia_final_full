"""gemini_second_opinion: Agent B only. Sends the IMAGE ONLY (no farm data, no crop notes) to Gemini."""

from __future__ import annotations

import json
import re

from pydantic import BaseModel

from ..llm.base import ProviderError
from ..vision.vlm import data_url
from .base import Tool, ToolContext, ToolResult


class SecondOpinionArgs(BaseModel):
    """No arguments: the photo comes from the trusted request, never from model output."""


_PROMPT = ("Look at this plant photo. In one JSON object give: plant (string|null), health_status "
           '("healthy"|"unhealthy"|"uncertain"), visible_symptoms (up to 4 short strings), possible_issue '
           "(string|null, phrased as a possibility). Observable facts only.")


def make_second_opinion_tool(gemini) -> Tool:
    async def run(ctx: ToolContext, a: SecondOpinionArgs, call_id: str) -> ToolResult:
        if ctx.image is None:
            return ToolResult(ok=False, status="error", reason="no_image", data={"error": "no image in this request"},
                              summary="no image")
        if gemini is None or not gemini.configured:
            return ToolResult(ok=False, status="unavailable", reason="gemini_not_configured",
                              data={"error": "Gemini not configured"}, summary="second opinion unavailable")
        from ..vision.vlm import prepare_image

        try:
            jpeg = prepare_image(ctx.image).jpeg
            msgs = [{"role": "user", "content": [{"type": "text", "text": _PROMPT},
                                                 {"type": "image_url", "image_url": {"url": data_url(jpeg)}}]}]
            res = await gemini.chat(msgs, json_mode=True, temperature=0.1, max_tokens=500)
        except ProviderError as exc:
            return ToolResult(ok=False, status="unavailable", reason=f"gemini_{exc.code}",
                              data={"error": f"gemini unavailable ({exc.code})"}, summary="second opinion unavailable")
        except Exception:  # noqa: BLE001
            return ToolResult(ok=False, status="error", reason="second_opinion_failed",
                              data={"error": "second opinion failed"}, summary="second opinion failed")
        try:
            text = re.sub(r"^```(?:json)?|```$", "", res.content.strip(), flags=re.M).strip()
            opinion = json.loads(text)
        except ValueError:
            opinion = {"raw": res.content[:300]}
        ctx.extra["second_opinion"] = opinion
        return ToolResult(data={"second_opinion": opinion, "note": "independent image-only opinion; not a diagnosis"},
                          summary="second opinion received")

    return Tool("gemini_second_opinion", "vision",
                "Independent image-only second opinion from Gemini (Agent B only; never receives farm data).",
                SecondOpinionArgs, run, 60.0)
