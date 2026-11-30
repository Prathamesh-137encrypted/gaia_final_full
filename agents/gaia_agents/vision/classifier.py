"""Disease classification hooks for Agent B:
1) ConvNeXtCheckpointClassifier (Stage 1 trained Maharashtra 169-class ConvNeXt-Tiny .pt with T=1.1943 & crop-hint masking)
2) HFImageClassifier (optional Hugging Face image-classification checkpoint directory)
Heavy dependencies (torch, torchvision, transformers) are imported lazily.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


@dataclass
class ClassifierResult:
    label: str
    score: float
    top: list[tuple[str, float]]
    candidates: list[dict[str, Any]] = field(default_factory=list)
    top1_prob: float = 0.0
    margin: float = 0.0
    resolved_crop: str | None = None

    def __post_init__(self) -> None:
        if not self.top1_prob and self.top:
            self.top1_prob = float(self.top[0][1])
        if not self.margin and len(self.top) > 1:
            self.margin = round(float(self.top[0][1]) - float(self.top[1][1]), 4)


class ImageClassifier(Protocol):
    name: str

    def predict(self, image: Any, crop_hint: str | None = None) -> ClassifierResult: ...


class HFImageClassifier:
    name = "convnext"

    def __init__(self, path: str):
        import torch
        from transformers import AutoImageProcessor, AutoModelForImageClassification

        self._torch = torch
        self._processor = AutoImageProcessor.from_pretrained(path)
        self._model = AutoModelForImageClassification.from_pretrained(path).eval()

    def predict(self, image: Any, crop_hint: str | None = None) -> ClassifierResult:  # noqa: ARG002
        torch = self._torch
        inputs = self._processor(images=image, return_tensors="pt")
        with torch.no_grad():
            logits = self._model(**inputs).logits[0]
        probs = torch.softmax(logits, dim=-1)
        k = min(3, probs.numel())
        scores, idx = probs.topk(k)
        id2label = self._model.config.id2label
        top = [(str(id2label[int(i)]), float(s)) for s, i in zip(scores, idx)]
        return ClassifierResult(top[0][0], top[0][1], top)


class ConvNeXtCheckpointClassifier:
    """Stage-1 trained ConvNeXt-Tiny (.pt) with temperature calibration and crop-hint logit masking."""

    name = "convnext_maharashtra"

    def __init__(self, checkpoint_path: str | Path, device: str = "cuda:0") -> None:
        import torch
        import torch.nn as nn
        import torch.nn.functional as F
        from torchvision import models, transforms

        from .maharashtra_schema import MAHARASHTRA_CLASSES, resolve_crop_name

        self._torch = torch
        self._F = F
        self._classes = MAHARASHTRA_CLASSES
        self._resolve_crop = resolve_crop_name

        ckpt = torch.load(str(checkpoint_path), map_location="cpu", weights_only=False)
        self.class_names: list[str] = list(ckpt["class_names"])
        self.temperature: float = float(ckpt.get("temperature", 1.1943))
        self.image_size: int = int(ckpt.get("image_size", 320))
        self.device = torch.device(device if torch.cuda.is_available() else "cpu")

        model = models.convnext_tiny(weights=None)
        in_features = model.classifier[2].in_features
        model.classifier[2] = nn.Sequential(
            nn.Dropout(p=0.2),
            nn.Linear(in_features, len(self.class_names)),
        )
        model.load_state_dict(ckpt["state_dict"])
        model.to(self.device)
        model.eval()
        self.model = model

        resize_dim = int(round(self.image_size * 1.1))
        self.transform = transforms.Compose(
            [
                transforms.Resize(resize_dim),
                transforms.CenterCrop(self.image_size),
                transforms.ToTensor(),
                transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
            ]
        )

        self.crop_to_indices: dict[str, list[int]] = {}
        for idx, cid in enumerate(self.class_names):
            entry = self._classes.get(cid)
            if entry is not None:
                self.crop_to_indices.setdefault(entry.plant.lower(), []).append(idx)

    def predict(self, image: Any, crop_hint: str | None = None, top_k: int = 3) -> ClassifierResult:
        res = self.predict_candidates(image, crop_hint=crop_hint, top_k=top_k)
        cands = res["candidates"]
        top = [(c["class_id"], c["probability"]) for c in cands]
        return ClassifierResult(
            label=top[0][0] if top else "",
            score=float(res["top1_prob"]),
            top=top,
            candidates=cands,
            top1_prob=float(res["top1_prob"]),
            margin=float(res["margin"]),
            resolved_crop=res["resolved_crop"],
        )

    def predict_candidates(
        self,
        image: Any,
        crop_hint: str | None = None,
        top_k: int = 3,
    ) -> dict[str, Any]:
        torch = self._torch
        F = self._F
        with torch.inference_mode():
            tensor = self.transform(image.convert("RGB")).unsqueeze(0).to(self.device)
            if self.device.type == "cuda":
                with torch.amp.autocast("cuda", dtype=torch.bfloat16):
                    logits = self.model(tensor).float()[0]
            else:
                logits = self.model(tensor).float()[0]

        resolved_crop = self._resolve_crop(crop_hint)
        valid_indices: list[int] | None = None
        if resolved_crop and resolved_crop.lower() in self.crop_to_indices:
            valid_indices = self.crop_to_indices[resolved_crop.lower()]
            masked_logits = torch.full_like(logits, -1e9)
            masked_logits[valid_indices] = logits[valid_indices]
            probs = F.softmax(masked_logits / max(self.temperature, 0.05), dim=0)
        else:
            probs = F.softmax(logits / max(self.temperature, 0.05), dim=0)

        k = min(top_k, len(self.class_names) if valid_indices is None else len(valid_indices))
        top_probs, top_idxs = torch.topk(probs, k=k)
        candidates: list[dict[str, Any]] = []
        for p, idx in zip(top_probs.tolist(), top_idxs.tolist()):
            cid = self.class_names[idx]
            entry = self._classes.get(cid)
            if entry is not None:
                candidates.append(
                    {
                        "class_id": cid,
                        "plant": entry.plant,
                        "condition": entry.condition,
                        "health_status": entry.health_status,
                        "probability": round(float(p), 4),
                    }
                )
            else:
                candidates.append(
                    {
                        "class_id": cid,
                        "plant": cid.split("___")[0],
                        "condition": cid.split("___")[-1].replace("_", " "),
                        "health_status": "uncertain",
                        "probability": round(float(p), 4),
                    }
                )

        p1 = candidates[0]["probability"] if candidates else 0.0
        p2 = candidates[1]["probability"] if len(candidates) > 1 else 0.0
        return {
            "resolved_crop": resolved_crop,
            "candidates": candidates,
            "top1_prob": p1,
            "margin": round(p1 - p2, 4),
        }


def load_classifier(path: str | None, device: str = "cuda:0") -> tuple[ImageClassifier | None, str | None]:
    """Returns (classifier, disabled_reason). Supports both `.pt` checkpoints and HF model directories."""
    if not path:
        return None, "not_configured"
    if not os.path.exists(path):
        return None, "classifier_path_not_found"
    p = Path(path)
    pt_target = p if p.is_file() else (p / "model.pt")
    try:
        if pt_target.is_file() and pt_target.suffix in (".pt", ".pth"):
            return ConvNeXtCheckpointClassifier(pt_target, device=device), None
        return HFImageClassifier(path), None
    except ImportError:
        return None, "classifier_dependency_missing"
    except Exception:  # noqa: BLE001
        return None, "classifier_load_failed"
