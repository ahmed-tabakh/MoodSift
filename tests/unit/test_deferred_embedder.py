from pathlib import Path

from src.app.deferred_embedder import DeferredEmbedder


class FakeEmbedder:
    @property
    def is_available(self) -> bool:
        return True

    @property
    def model_version(self) -> str:
        return "clip-v1"

    @property
    def dimensions(self) -> int:
        return 3

    def embed_image(self, image_path: Path) -> tuple[float, ...]:
        return (1.0, 0.0, 0.0)

    def embed_query(self, query_text: str) -> tuple[float, ...]:
        return (0.0, 1.0, 0.0)


def test_not_ready_never_builds_embedder() -> None:
    calls: list[bool] = []
    embedder = DeferredEmbedder(
        ready=lambda: False, factory=lambda: calls.append(True) or FakeEmbedder()
    )
    assert embedder.is_available is False
    assert calls == []


def test_ready_builds_once_and_delegates() -> None:
    calls: list[bool] = []
    embedder = DeferredEmbedder(
        ready=lambda: True, factory=lambda: calls.append(True) or FakeEmbedder()
    )
    assert embedder.is_available is True
    assert embedder.model_version == "clip-v1"
    assert embedder.dimensions == 3
    assert embedder.embed_image(Path("/tmp/image.jpg")) == (1.0, 0.0, 0.0)
    assert embedder.embed_query("laptop") == (0.0, 1.0, 0.0)
    assert calls == [True]
