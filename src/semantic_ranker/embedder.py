import os
from collections.abc import Iterable
from pathlib import Path
from typing import Protocol, cast

import numpy as np

from src.contracts.model_catalog import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL_VERSION,
    TEXT_MODEL,
    VISION_MODEL,
)

MODEL_VERSION = EMBEDDING_MODEL_VERSION
DIMENSIONS = EMBEDDING_DIMENSIONS


class _EmbeddingModel(Protocol):
    def embed(self, inputs: object, **kwargs: object) -> Iterable[object]: ...


class FastEmbedSemanticEmbedder:
    def __init__(self, cache_dir: Path | None = None) -> None:
        self._cache_dir = str(cache_dir) if cache_dir is not None else None
        self._image_model: _EmbeddingModel | None = None
        self._text_model: _EmbeddingModel | None = None
        self._available: bool | None = None

    @property
    def is_available(self) -> bool:
        if self._available is None:
            self._load()
        return bool(self._available)

    @property
    def model_version(self) -> str:
        return MODEL_VERSION

    @property
    def dimensions(self) -> int:
        return DIMENSIONS

    def _load(self) -> None:
        if self._available is not None:
            return
        try:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            from fastembed import ImageEmbedding, TextEmbedding

            image_model = ImageEmbedding(model_name=VISION_MODEL, cache_dir=self._cache_dir)
            text_model = TextEmbedding(model_name=TEXT_MODEL, cache_dir=self._cache_dir)
        except Exception:
            self._available = False
            return
        self._image_model = cast(_EmbeddingModel, image_model)
        self._text_model = cast(_EmbeddingModel, text_model)
        self._available = True

    def embed_image(self, image_path: Path) -> tuple[float, ...]:
        if not self.is_available or self._image_model is None:
            raise RuntimeError("CLIP image model is unavailable")
        vector = next(iter(self._image_model.embed(str(image_path))))
        return tuple(float(value) for value in np.asarray(vector, dtype=np.float32))

    def embed_query(self, query_text: str) -> tuple[float, ...]:
        if not self.is_available or self._text_model is None:
            raise RuntimeError("CLIP text model is unavailable")
        vector = next(iter(self._text_model.embed([query_text])))
        return tuple(float(value) for value in np.asarray(vector, dtype=np.float32))
