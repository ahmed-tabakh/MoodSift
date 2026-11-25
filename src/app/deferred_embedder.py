from collections.abc import Callable
from pathlib import Path
from threading import Lock

from src.contracts.ports import SemanticEmbedder


class DeferredEmbedder:
    def __init__(
        self,
        ready: Callable[[], bool],
        factory: Callable[[], SemanticEmbedder],
    ) -> None:
        self._ready = ready
        self._factory = factory
        self._embedder: SemanticEmbedder | None = None
        self._lock = Lock()

    @property
    def is_available(self) -> bool:
        if not self._ready():
            return False
        return self._resolve().is_available

    @property
    def model_version(self) -> str:
        return self._resolve().model_version

    @property
    def dimensions(self) -> int:
        return self._resolve().dimensions

    def embed_image(self, image_path: Path) -> tuple[float, ...]:
        return self._resolve().embed_image(image_path)

    def embed_query(self, query_text: str) -> tuple[float, ...]:
        return self._resolve().embed_query(query_text)

    def _resolve(self) -> SemanticEmbedder:
        with self._lock:
            if self._embedder is None:
                self._embedder = self._factory()
            return self._embedder
