"""Trained Two-Stage Hybrid Vision Engine for Agent B:
Stage 1: Calibrated ConvNeXt-Tiny classifier (169 Maharashtra classes, 27 crops, T=1.1943, 320x320, crop-hint masking)
Stage 2: Qwen3-VL-2B-Instruct-bnb-4bit + QLoRA adapter (raw_observations first, strict JSON, single GPU semaphore)
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageOps

from ..config import Settings
from ..schemas import Visual
from .capture_guidance import assess_image_quality, get_recapture_guidance
from .classifier import ConvNeXtCheckpointClassifier
from .maharashtra_schema import MAHARASHTRA_CLASSES, SYSTEM_PROMPT, build_user_prompt, resolve_crop_name
from .vlm import ISSUE_CATEGORIES

MIN_PIXELS = 112 * 112
MAX_PIXELS = 384 * 384
SKIP_QUANT_MODULES = [
    "model.visual",
    "model.language_model.embed_tokens",
    "lm_head",
    "visual",
    "embed_tokens",
    "merger",
]
_NON_PLANT_LABELS = {
    "not a plant",
    "non-plant",
    "non plant",
    "not plant",
    "no plant",
    "background",
    "inanimate object",
    "other object",
    "uncertain",
}
_POSSIBILITY_RE = re.compile(r"^(possible|possibly|may be|might be|likely|probable|could be|suspected)", re.I)


class HybridVisionUnavailable(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def _windows_memory_status() -> dict[str, float] | None:
    if os.name != "nt":
        return None

    class _MEMSTAT(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    st = _MEMSTAT()
    st.dwLength = ctypes.sizeof(_MEMSTAT)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
        return None
    gb = 1024**3
    return {
        "free_ram_gb": round(st.ullAvailPhys / gb, 2),
        "free_commit_gb": round(st.ullAvailPageFile / gb, 2),
    }


def _check_memory_for_hybrid_load(device: str) -> None:
    mem = _windows_memory_status()
    if mem is not None and mem["free_commit_gb"] < 2.2:
        raise HybridVisionUnavailable(
            "insufficient_commit_memory",
            f"free_commit={mem['free_commit_gb']}GB (<2.2GB needed for QLoRA load)",
        )
    if "cuda" in (device or "").lower():
        try:
            import torch

            if torch.cuda.is_available():
                free_b, _ = torch.cuda.mem_get_info()
                free_mb = free_b / (1024**2)
                if free_mb < 2200:
                    raise HybridVisionUnavailable(
                        "insufficient_vram",
                        f"free_vram={free_mb:.0f}MiB (<2200MiB needed for 4-bit Qwen3-VL-2B)",
                    )
        except ImportError:
            pass


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = re.sub(r"<think>.*?</think>", "", (raw_text or "").strip(), flags=re.S | re.I)
    text = re.sub(r"<think>.*$", "", text, flags=re.S | re.I).strip()
    if not text:
        return None
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    if fence_match:
        text = fence_match.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _default_vlm_loader(
    adapter_dir: Path,
    base_model_id: str,
    local_files_only: bool,
    hf_home: str | None,
) -> tuple[Any, Any]:
    if hf_home:
        os.environ["HF_HOME"] = hf_home
    import torch
    from peft import PeftModel
    from transformers import AutoConfig, AutoProcessor, Qwen3VLForConditionalGeneration

    _check_memory_for_hybrid_load("cuda:0" if torch.cuda.is_available() else "cpu")
    proc_src = str(adapter_dir) if (adapter_dir / "preprocessor_config.json").exists() else base_model_id
    processor = AutoProcessor.from_pretrained(
        proc_src,
        min_pixels=MIN_PIXELS,
        max_pixels=MAX_PIXELS,
        local_files_only=local_files_only,
    )
    cfg = AutoConfig.from_pretrained(base_model_id, local_files_only=local_files_only)
    if getattr(cfg, "quantization_config", None):
        cfg.quantization_config["llm_int8_skip_modules"] = list(SKIP_QUANT_MODULES)
    has_cuda = torch.cuda.is_available()
    base_model = Qwen3VLForConditionalGeneration.from_pretrained(
        base_model_id,
        config=cfg,
        dtype=torch.bfloat16 if has_cuda else torch.float32,
        device_map={"": 0} if has_cuda else "cpu",
        local_files_only=local_files_only,
    )
    model = PeftModel.from_pretrained(base_model, str(adapter_dir))
    model.eval()
    return model, processor


def _default_vlm_predict(
    model: Any,
    processor: Any,
    image: Image.Image,
    *,
    crop_hint: str | None,
    candidates: list[dict[str, Any]] | None,
    max_new_tokens: int,
) -> dict[str, Any]:
    import torch

    user_prompt = build_user_prompt(crop_hint=crop_hint, candidates=candidates)
    msgs = [
        {"role": "system", "content": [{"type": "text", "text": SYSTEM_PROMPT}]},
        {"role": "user", "content": [{"type": "image", "image": image}, {"type": "text", "text": user_prompt}]},
    ]
    prompt_text = processor.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
    inputs = processor(text=[prompt_text], images=[image], padding=False, return_tensors="pt").to(model.device)
    with torch.inference_mode():
        output_ids = model.generate(**inputs, max_new_tokens=max_new_tokens, do_sample=False)
    prompt_width = int(inputs["input_ids"].shape[1])
    raw_text = processor.batch_decode(output_ids[:, prompt_width:], skip_special_tokens=True)[0].strip()
    parsed = _extract_json_object(raw_text)
    return {"raw_text": raw_text, "parsed": parsed, "valid_json": parsed is not None}


class HybridVisionEngine:
    """Single-lifecycle, GPU-semaphore-protected Stage 1 + Stage 2 hybrid diagnostic engine."""

    def __init__(
        self,
        settings: Settings,
        *,
        classifier: Any | None = None,
        vlm_model: Any | None = None,
        vlm_processor: Any | None = None,
        vlm_loader: Callable[[Path, str, bool, str | None], tuple[Any, Any]] | None = None,
        vlm_predict_fn: Callable[..., dict[str, Any]] | None = None,
        classifier_factory: Callable[[Path, str], Any] | None = None,
        gpu_semaphore: threading.Semaphore | None = None,
    ) -> None:
        self.settings = settings
        self._classifier = classifier
        self._vlm_model = vlm_model
        self._vlm_processor = vlm_processor
        self._vlm_loader = vlm_loader or _default_vlm_loader
        self._vlm_predict_fn = vlm_predict_fn or _default_vlm_predict
        self._classifier_factory = classifier_factory or (
            lambda path, device: ConvNeXtCheckpointClassifier(path, device=device)
        )
        self._load_lock = threading.Lock()
        self._gpu_sem = gpu_semaphore or threading.Semaphore(max(1, settings.gpu_concurrency))
        self._loaded = self._vlm_model is not None and self._vlm_processor is not None
        self._stage1_error: str | None = None
        self._stage2_error: str | None = None

    def _effective_adapter_dir(self) -> Path | None:
        for raw in (self.settings.hybrid_adapter_dir, self.settings.hybrid_fallback_adapter_dir):
            if raw:
                p = Path(raw)
                if (p / "adapter_config.json").exists():
                    return p
        return None

    def _effective_classifier_pt(self) -> Path | None:
        raw = self.settings.vision_classifier_path
        if not raw:
            return None
        p = Path(raw)
        if p.is_file() and p.suffix in (".pt", ".pth"):
            return p
        if p.is_dir() and (p / "model.pt").is_file():
            return p / "model.pt"
        return None

    @property
    def configured(self) -> bool:
        return (self._vlm_model is not None and self._vlm_processor is not None) or (
            self._effective_adapter_dir() is not None
        )

    @property
    def loaded(self) -> bool:
        return self._loaded

    def status(self) -> dict[str, Any]:
        adapter_dir = self._effective_adapter_dir()
        ckpt = self._effective_classifier_pt()
        return {
            "configured": self.configured,
            "loaded": self._loaded,
            "base_model": self.settings.hybrid_base_model_id,
            "adapter": adapter_dir.name if adapter_dir else None,
            "stage1_configured": ckpt is not None or self._classifier is not None,
            "stage1_loaded": self._classifier is not None,
            "stage1_error": self._stage1_error,
            "stage2_error": self._stage2_error,
        }

    def ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._load_lock:
            if self._loaded:
                return
            adapter_dir = self._effective_adapter_dir()
            if adapter_dir is None:
                self._stage2_error = "hybrid_adapter_not_configured"
                raise HybridVisionUnavailable("hybrid_adapter_not_configured")
            try:
                self._vlm_model, self._vlm_processor = self._vlm_loader(
                    adapter_dir,
                    self.settings.hybrid_base_model_id,
                    self.settings.local_files_only,
                    self.settings.hf_home,
                )
                self._stage2_error = None
            except HybridVisionUnavailable:
                raise
            except ImportError as exc:
                self._stage2_error = f"hybrid_dependency_missing: {exc}"
                raise HybridVisionUnavailable("hybrid_dependency_missing", str(exc)) from None
            except Exception as exc:  # noqa: BLE001
                self._stage2_error = f"{type(exc).__name__}: {exc}"
                raise HybridVisionUnavailable("hybrid_load_failed", f"{type(exc).__name__}: {exc}") from None

            if self._classifier is None:
                ckpt = self._effective_classifier_pt()
                if ckpt is not None:
                    try:
                        self._classifier = self._classifier_factory(ckpt, self.settings.classifier_device)
                        self._stage1_error = None
                    except Exception as exc:  # noqa: BLE001
                        self._classifier = None
                        self._stage1_error = f"{type(exc).__name__}"
                else:
                    self._stage1_error = "stage1_checkpoint_missing"
            self._loaded = True

    def diagnose_sync(self, image: Image.Image, crop_hint: str | None = None) -> tuple[Visual, dict[str, Any]]:
        t0 = time.perf_counter()
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        if max(rgb.size) > 1600:
            rgb.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        quality_info = assess_image_quality(rgb)
        resolved_crop = resolve_crop_name(crop_hint)

        self.ensure_loaded()
        conf_threshold = float(self.settings.hybrid_conf_threshold)
        margin_threshold = float(self.settings.hybrid_margin_threshold)

        with self._gpu_sem:
            cls_res: dict[str, Any] | None = None
            if self._classifier is not None:
                if hasattr(self._classifier, "predict_candidates"):
                    cls_res = self._classifier.predict_candidates(rgb, crop_hint=resolved_crop, top_k=3)
                else:
                    cr = self._classifier.predict(rgb)
                    cls_res = {
                        "resolved_crop": resolved_crop,
                        "candidates": [
                            {"class_id": lbl, "plant": lbl.split("___")[0], "condition": lbl.split("___")[-1],
                             "health_status": "uncertain", "probability": round(float(sc), 4)}
                            for lbl, sc in cr.top
                        ],
                        "top1_prob": round(float(cr.score), 4),
                        "margin": round(float(cr.margin), 4),
                    }

            candidates = (cls_res or {}).get("candidates") or []
            if not quality_info["is_acceptable"]:
                visual, extra = self._assemble_quality_rejected(quality_info, resolved_crop, cls_res)
                return visual, {
                    **extra,
                    "timings": {"total_ms": round((time.perf_counter() - t0) * 1000, 1)},
                    "route": {"name": "hybrid_local", "model": f"{self.settings.hybrid_base_model_id}", "fallback_used": False},
                }

            vlm_res = self._vlm_predict_fn(
                self._vlm_model,
                self._vlm_processor,
                rgb,
                crop_hint=resolved_crop,
                candidates=candidates[:3] if candidates else None,
                max_new_tokens=int(self.settings.hybrid_max_new_tokens),
            )

        visual, extra = self._assemble_result(
            quality_info, resolved_crop, cls_res, vlm_res, conf_threshold, margin_threshold
        )
        extra["timings"] = {"total_ms": round((time.perf_counter() - t0) * 1000, 1)}
        extra["route"] = {"name": "hybrid_local", "model": self.settings.hybrid_base_model_id, "fallback_used": False}
        return visual, extra

    async def diagnose(self, image: Image.Image, crop_hint: str | None = None) -> tuple[Visual, dict[str, Any]]:
        return await asyncio.to_thread(self.diagnose_sync, image, crop_hint)

    @staticmethod
    def _norm_quality(q: str | None) -> str:
        val = (q or "fair").lower()
        return val if val in ("good", "fair", "poor") else ("fair" if val == "moderate" else "poor")

    @staticmethod
    def _norm_categories(cats: list[Any]) -> list[str]:
        valid = set(ISSUE_CATEGORIES)
        out: list[str] = []
        for c in cats or []:
            s = str(c).strip().lower().replace("colouring", "coloration")
            if s in valid and s not in out:
                out.append(s)
        return out[:4]

    def _assemble_quality_rejected(
        self,
        quality_info: dict[str, Any],
        resolved_crop: str | None,
        cls_res: dict[str, Any] | None,
    ) -> tuple[Visual, dict[str, Any]]:
        candidates = (cls_res or {}).get("candidates") or []
        top_ids = [c["class_id"] for c in candidates[:2]]
        plant = resolved_crop or (candidates[0]["plant"] if candidates else None)
        issues_str = ", ".join(quality_info["issues"])
        recapture = get_recapture_guidance(plant, top_ids, quality_info)
        conf = round(float(cls_res["top1_prob"]), 2) if cls_res else 0.0
        conf = min(conf, 0.5)
        raw_obs = {
            "leaf_shape": "unresolvable due to poor image quality",
            "lesion_color": "cannot determine reliably",
            "lesion_texture_and_elevation": "cannot determine reliably",
            "pattern_location": "unresolvable",
        }
        v = Visual(
            is_plant=True,
            plant=plant,
            health_status="uncertain",
            diagnosis=None,
            issue_categories=[],
            evidence=[f"Image quality check flagged: {issues_str}."],
            assumptions=["Poor image sharpness or exposure prevents trustworthy visual diagnosis."],
            severity="unknown",
            confidence=conf,
            image_quality="poor",
            differential=[c["condition"] for c in candidates[:2]],
            raw_observations=raw_obs,
            top_candidates=candidates,
            is_confused=False,
            uncertainty_reason=f"Image quality failed pre-check ({issues_str}).",
            recommended_capture=recapture,
            hybrid_mode="hybrid" if cls_res is not None else "vlm_only_degraded",
        )
        return v, {"quality_metrics": quality_info, "classifier_used": cls_res is not None, "vlm_skipped": True}

    def _assemble_result(
        self,
        quality_info: dict[str, Any],
        resolved_crop: str | None,
        cls_res: dict[str, Any] | None,
        vlm_res: dict[str, Any],
        conf_threshold: float,
        margin_threshold: float,
    ) -> tuple[Visual, dict[str, Any]]:
        parsed = dict(vlm_res.get("parsed") or {})
        raw_obs = parsed.get("raw_observations") if isinstance(parsed.get("raw_observations"), dict) else None
        candidates = (cls_res or {}).get("candidates") or []
        hybrid_mode = "hybrid" if cls_res is not None else "vlm_only_degraded"
        q_label = self._norm_quality(quality_info.get("image_quality"))
        is_plant_val = parsed.get("is_plant")
        if is_plant_val is None:
            plant_str = str(parsed.get("plant") or "").strip().lower()
            is_plant = plant_str not in (_NON_PLANT_LABELS - {"uncertain"}) if plant_str else True
        else:
            is_plant = bool(is_plant_val)

        if not is_plant:
            v = Visual(
                is_plant=False,
                plant=None,
                health_status="uncertain",
                diagnosis=None,
                issue_categories=[],
                evidence=[str(x) for x in (parsed.get("visible_evidence") or parsed.get("evidence") or [])[:4]],
                assumptions=[str(x) for x in (parsed.get("assumptions") or [])[:4]],
                severity="unknown",
                confidence=0.1,
                image_quality=q_label,
                differential=[],
                raw_observations=raw_obs,
                top_candidates=candidates,
                is_confused=False,
                uncertainty_reason="Image does not appear to show a plant or leaf.",
                recommended_capture=get_recapture_guidance(resolved_crop, [], quality_info),
                hybrid_mode=hybrid_mode,
            )
            return v, {"quality_metrics": quality_info, "classifier_used": cls_res is not None}

        if cls_res is not None and candidates:
            p1 = float(cls_res["top1_prob"])
            margin = float(cls_res["margin"])
            c1 = candidates[0]
            c2 = candidates[1] if len(candidates) > 1 else None
            plant_out = resolved_crop or c1["plant"]
            is_low_conf = p1 < conf_threshold
            is_small_margin = (c2 is not None) and (margin < margin_threshold)
            vlm_uncertain = str(parsed.get("health_status") or "").lower() == "uncertain"

            if is_low_conf or is_small_margin or vlm_uncertain:
                top_ids = [c["class_id"] for c in candidates[:2]]
                if is_small_margin and c2 is not None:
                    reason = (
                        f"Top-2 diseases are too close in visual confidence: {c1['condition']} ({round(p1 * 100)}%) "
                        f"vs {c2['condition']} ({round(c2['probability'] * 100)}%)."
                    )
                    diag = f"Possible {c1['condition']} or {c2['condition']}"
                elif is_low_conf:
                    reason = (
                        f"Highest candidate confidence ({c1['condition']}: {round(p1 * 100)}%) "
                        f"is below the {round(conf_threshold * 100)}% certainty threshold."
                    )
                    diag = None
                else:
                    reason = "Visual-first VLM flagged image findings as uncertain."
                    diag = None
                v = Visual(
                    is_plant=True,
                    plant=plant_out,
                    health_status="uncertain",
                    diagnosis=diag,
                    issue_categories=self._norm_categories(parsed.get("issue_categories") or []),
                    evidence=[str(x) for x in (parsed.get("visible_evidence") or parsed.get("evidence") or [])[:4]],
                    assumptions=[str(x) for x in (parsed.get("assumptions") or ["Visual signs are ambiguous from a single angle."])[:4]],
                    severity="unknown",
                    confidence=round(min(1.0, max(0.0, p1)), 2),
                    image_quality=q_label,
                    differential=[c["condition"] for c in candidates[:3]],
                    raw_observations=raw_obs,
                    top_candidates=candidates,
                    is_confused=bool(is_small_margin),
                    uncertainty_reason=reason,
                    recommended_capture=get_recapture_guidance(plant_out, top_ids, quality_info),
                    hybrid_mode=hybrid_mode,
                )
                return v, {"quality_metrics": quality_info, "classifier_used": True, "vlm_valid_json": vlm_res.get("valid_json")}

            top_entry = MAHARASHTRA_CLASSES.get(c1["class_id"])
            health = top_entry.health_status if top_entry else str(c1["health_status"])
            cond = top_entry.condition if top_entry else str(c1["condition"])
            poss_diag = str(parsed.get("possible_diagnosis") or (top_entry.possible_diagnosis if top_entry else f"Possible {cond}"))
            if health == "healthy":
                poss_diag = None
            elif poss_diag and not _POSSIBILITY_RE.match(poss_diag):
                poss_diag = f"Possible {poss_diag[0].lower() + poss_diag[1:]}"
            cats_raw = list(top_entry.issue_categories) if top_entry else (parsed.get("issue_categories") or [])
            ev_raw = parsed.get("visible_evidence") or (list(top_entry.visible_evidence) if top_entry else [])
            assump_raw = parsed.get("assumptions") or (list(top_entry.assumptions) if top_entry else [])
            diff_raw = [c["condition"] for c in candidates[1:3]] or (list(top_entry.differential) if top_entry else [])
            v = Visual(
                is_plant=True,
                plant=plant_out,
                health_status=health if health in ("healthy", "unhealthy", "uncertain") else "uncertain",
                diagnosis=poss_diag,
                issue_categories=self._norm_categories(cats_raw),
                evidence=[str(x) for x in ev_raw[:4]],
                assumptions=[str(x) for x in assump_raw[:4]],
                severity="moderate" if health == "unhealthy" else "unknown",
                confidence=round(min(1.0, max(0.0, p1)), 2),
                image_quality=q_label,
                differential=[str(x) for x in diff_raw[:3]],
                raw_observations=raw_obs or (dict(top_entry.raw_observations) if top_entry else None),
                top_candidates=candidates,
                is_confused=False,
                uncertainty_reason=None,
                recommended_capture=[],
                hybrid_mode="hybrid",
            )
            return v, {"quality_metrics": quality_info, "classifier_used": True, "vlm_valid_json": vlm_res.get("valid_json")}

        # VLM-only degraded path (Stage 1 unavailable)
        health_raw = str(parsed.get("health_status") or "uncertain").lower()
        health = health_raw if health_raw in ("healthy", "unhealthy", "uncertain") else "uncertain"
        cond_text = str(parsed.get("possible_diagnosis") or parsed.get("condition") or "").strip() or None
        if health == "healthy":
            cond_text = None
        elif health == "unhealthy" and cond_text and not _POSSIBILITY_RE.match(cond_text):
            cond_text = f"Possible {cond_text[0].lower() + cond_text[1:]}"
        recap = get_recapture_guidance(parsed.get("plant") or resolved_crop, [], quality_info) if health == "uncertain" else []
        v = Visual(
            is_plant=True,
            plant=(str(parsed.get("plant") or resolved_crop or "").strip() or None),
            health_status=health,
            diagnosis=cond_text,
            issue_categories=self._norm_categories(parsed.get("issue_categories") or []),
            evidence=[str(x) for x in (parsed.get("visible_evidence") or parsed.get("evidence") or [])[:4]],
            assumptions=[str(x) for x in (parsed.get("assumptions") or [])[:4]],
            severity="unknown",
            confidence=0.5 if health != "uncertain" else 0.3,
            image_quality=q_label,
            differential=[str(x) for x in (parsed.get("differential") or [])[:3]],
            raw_observations=raw_obs,
            top_candidates=[],
            is_confused=False,
            uncertainty_reason="Degraded VLM-only mode without calibrated Stage 1 classifier." if health == "uncertain" else None,
            recommended_capture=recap,
            hybrid_mode="vlm_only_degraded",
        )
        return v, {"quality_metrics": quality_info, "classifier_used": False, "vlm_valid_json": vlm_res.get("valid_json")}
