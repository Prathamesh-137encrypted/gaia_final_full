"""Optional ConvNeXt (or any HF image-classification) hook. Disabled unless GAIA_VISION_CLASSIFIER_PATH is set.
Heavy dependencies (torch, transformers) are imported lazily; if missing the hook stays off with a clear reason."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol


@dataclass
class ClassifierResult:
    label: str
    score: float
    top: list[tuple[str, float]]


class ImageClassifier(Protocol):
    name: str

    def predict(self, image) -> ClassifierResult: ...


class HFImageClassifier:
    name = "convnext"

    def __init__(self, path: str):
        import torch  # noqa: WPS433 (lazy)
        from transformers import AutoImageProcessor, AutoModelForImageClassification

        self._torch = torch
        self._processor = AutoImageProcessor.from_pretrained(path)
        self._model = AutoModelForImageClassification.from_pretrained(path).eval()

    def predict(self, image) -> ClassifierResult:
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


def load_classifier(path: str | None) -> tuple[ImageClassifier | None, str | None]:
    """Returns (classifier, disabled_reason). Never raises."""
    if not path:
        return None, "not_configured"
    if not os.path.exists(path):
        return None, "classifier_path_not_found"
    try:
        return HFImageClassifier(path), None
    except ImportError:
        return None, "classifier_dependency_missing"
    except Exception:  # noqa: BLE001
        return None, "classifier_load_failed"
