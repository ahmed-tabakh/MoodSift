import json
import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from pydantic import TypeAdapter, ValidationError

from src.contracts.models import (
    AnalysisError,
    VisionAnalysisFailed,
    VisionAnalysisResult,
    VisionAnalysisSuccess,
)

MODEL_VERSION = "mirage-22mb-v1+tags-v2"
EXCLUDED_SCENE_KEYS = frozenset({"setting", "time_of_day", "lighting"})
NAN_PATTERN = re.compile(r"-?nan\(ind\)", re.IGNORECASE)
VISION_ADAPTER: TypeAdapter[VisionAnalysisSuccess] = TypeAdapter(VisionAnalysisSuccess)


class MirageClient(Protocol):
    def analyze(self, image_path: str) -> object: ...


class CactusMirageClient:
    def __init__(self, model: object) -> None:
        self._model = model

    def analyze(self, image_path: str) -> object:
        for name in ("analyze", "describe"):
            method = getattr(self._model, name, None)
            if callable(method):
                return cast(Callable[[str], object], method)(image_path)
        raise AttributeError("Mirage client has no supported inference method")


def _failure(error: AnalysisError) -> VisionAnalysisFailed:
    return VisionAnalysisFailed(error=error)


def _sanitize_json(raw: str) -> str:
    return NAN_PATTERN.sub("0.0", raw)


def _extract_payload(raw: object) -> object:
    if isinstance(raw, str):
        return cast(object, json.loads(_sanitize_json(raw)))
    return raw


def _coerce_bbox(value: object) -> dict[str, float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        coordinates = [max(0.0, min(1000.0, float(item))) for item in value]
    except (TypeError, ValueError):
        return None
    x1, y1, x2, y2 = coordinates
    if x2 <= x1 or y2 <= y1:
        return None
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2}


def _transform_objects(value: object) -> tuple[dict[str, object], ...]:
    if not isinstance(value, list):
        return ()
    objects: list[dict[str, object]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        label = item.get("label") or item.get("name")
        if not isinstance(label, str) or not label:
            continue
        bbox = _coerce_bbox(item.get("bbox"))
        if bbox is None:
            continue
        raw_score = item.get("score", 0.0)
        score = float(raw_score) if isinstance(raw_score, (int, float)) else 0.0
        objects.append(
            {
                "label": label[:64],
                "score": max(0.0, min(1.0, score)),
                "bbox": bbox,
            }
        )
    return tuple(objects)


def _scene_labels(value: object) -> list[str]:
    if isinstance(value, dict):
        label = value.get("label") or value.get("name") or value.get("tag")
        return [label] if isinstance(label, str) and label else []
    if isinstance(value, (list, tuple)):
        labels: list[str] = []
        for item in value:
            labels.extend(_scene_labels(item))
        return labels
    if isinstance(value, str):
        return [value]
    return []


def _normalize_tag(value: str) -> str | None:
    normalized = value.strip().lower()
    if not normalized:
        return None
    return normalized[:64]


def _transform_scene_tags(value: object) -> tuple[dict[str, object], ...]:
    tags: dict[str, float] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                normalized_key = _normalize_tag(key)
                if normalized_key is not None and normalized_key not in EXCLUDED_SCENE_KEYS:
                    tags.setdefault(normalized_key, 0.6)
            for label in _scene_labels(item):
                normalized = _normalize_tag(label)
                if normalized is not None:
                    tags.setdefault(normalized, 0.8)
    else:
        for label in _scene_labels(value):
            normalized = _normalize_tag(label)
            if normalized is not None:
                tags.setdefault(normalized, 0.8)
    return tuple({"tag": tag, "score": score} for tag, score in list(tags.items())[:16])


def _transform_mirage_payload(payload: object) -> object:
    if not isinstance(payload, dict):
        return payload
    if "scene_tags" in payload:
        return payload
    reasoning = payload.get("reasoning")
    if not isinstance(reasoning, str) or not reasoning:
        reasoning = "Mirage visual description"
    return {
        "status": "analyzed",
        "reasoning": reasoning,
        "objects": _transform_objects(payload.get("objects")),
        "scene_tags": _transform_scene_tags(payload.get("scene")),
        "model_version": MODEL_VERSION,
    }


class MirageVisionIndexer:
    def __init__(
        self,
        client: MirageClient | None = None,
        model_version: str = MODEL_VERSION,
    ) -> None:
        self._client = client
        self._model_version = model_version
        self._load_error: AnalysisError | None = None
        self._loaded = client is not None

    @property
    def is_available(self) -> bool:
        if self._client is None:
            self._load()
        return self._client is not None

    @property
    def model_version(self) -> str:
        return self._model_version

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            os.environ["CACTUS_TELEMETRY"] = "0"
            import cactus

            self._client = CactusMirageClient(cactus.Mirage())
        except Exception:
            self._load_error = AnalysisError.MODEL_LOAD_FAILED

    def analyze_image(self, image_path: Path) -> VisionAnalysisResult:
        if not image_path.exists():
            return _failure(AnalysisError.FILE_NOT_FOUND)
        if self._client is None:
            self._load()
        if self._client is None:
            return _failure(self._load_error or AnalysisError.MODEL_LOAD_FAILED)
        try:
            payload = _extract_payload(self._client.analyze(str(image_path)))
            transformed = _transform_mirage_payload(payload)
            if isinstance(transformed, dict):
                transformed = {**transformed, "model_version": self._model_version}
            return VISION_ADAPTER.validate_python(transformed)
        except json.JSONDecodeError:
            return _failure(AnalysisError.INVALID_JSON)
        except ValidationError:
            return _failure(AnalysisError.SCHEMA_MISMATCH)
        except TimeoutError:
            return _failure(AnalysisError.INFERENCE_TIMEOUT)
        except PermissionError:
            return _failure(AnalysisError.PERMISSION_DENIED)
        except FileNotFoundError:
            return _failure(AnalysisError.FILE_NOT_FOUND)
        except OSError:
            return _failure(AnalysisError.IO_ERROR)
        except Exception:
            return _failure(AnalysisError.INFERENCE_TIMEOUT)
