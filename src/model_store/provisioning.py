import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from src.contracts.model_catalog import TEXT_MODEL, VISION_MODEL
from src.model_store.paths import models_dir

MARKER_NAME = "provisioned.json"


class ProvisioningStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["missing", "provisioned", "failed"]
    cache_dir: str
    models: tuple[str, ...]


def _load_fastembed_models(cache_dir: Path) -> None:
    from fastembed import ImageEmbedding, TextEmbedding

    ImageEmbedding(model_name=VISION_MODEL, cache_dir=str(cache_dir))
    TextEmbedding(model_name=TEXT_MODEL, cache_dir=str(cache_dir))


class ModelProvisioner:
    def __init__(
        self,
        cache_dir: Path | None = None,
        models: tuple[str, ...] = (VISION_MODEL, TEXT_MODEL),
        loader: Callable[[Path], None] | None = None,
    ) -> None:
        self._cache_dir = cache_dir if cache_dir is not None else models_dir()
        self._models = models
        self._loader = loader if loader is not None else _load_fastembed_models

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    @property
    def marker_path(self) -> Path:
        return self._cache_dir / MARKER_NAME

    def status(self) -> ProvisioningStatus:
        if self._is_provisioned():
            return ProvisioningStatus(
                state="provisioned",
                cache_dir=str(self._cache_dir),
                models=self._models,
            )
        return ProvisioningStatus(
            state="missing",
            cache_dir=str(self._cache_dir),
            models=self._models,
        )

    def ensure(self) -> ProvisioningStatus:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        if self._is_provisioned():
            self.activate_offline_mode()
            return self.status()
        try:
            self._loader(self._cache_dir)
        except Exception:
            return ProvisioningStatus(
                state="failed",
                cache_dir=str(self._cache_dir),
                models=self._models,
            )
        self._write_marker()
        self.activate_offline_mode()
        return self.status()

    def activate_offline_mode(self) -> None:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

    def _is_provisioned(self) -> bool:
        return self._marker_matches() or self._cache_layouts_present()

    def _cache_layouts_present(self) -> bool:
        for model in self._models:
            folder = self._cache_dir / f"models--{model.replace('/', '--')}"
            if not folder.is_dir():
                return False
        return True

    def _marker_matches(self) -> bool:
        try:
            payload = json.loads(self.marker_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(payload, dict):
            return False
        recorded = payload.get("models")
        return isinstance(recorded, list) and tuple(recorded) == self._models

    def _write_marker(self) -> None:
        payload = {"models": list(self._models)}
        self.marker_path.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )
