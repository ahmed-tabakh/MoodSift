from pathlib import Path

import pytest
from PIL import Image

from src.thumbnails.cache import (
    MAX_DIMENSION,
    MIN_DIMENSION,
    ThumbnailCache,
    clamp_dimension,
)


def save_image(path: Path, size: tuple[int, int] = (200, 100)) -> Path:
    Image.new("RGB", size, (30, 120, 200)).save(path)
    return path


def test_creates_thumbnail_keyed_by_sha_and_size(tmp_path: Path) -> None:
    source = save_image(tmp_path / "source.png")
    cache = ThumbnailCache(tmp_path / "cache")
    sha256 = "a" * 64
    thumbnail = cache.get_or_create(source, sha256, 128)
    assert thumbnail is not None
    assert thumbnail == tmp_path / "cache" / "aa" / f"{sha256}-128.jpg"
    with Image.open(thumbnail) as image:
        assert image.width <= 128
        assert image.height <= 128


def test_reuses_existing_thumbnail(tmp_path: Path) -> None:
    source = save_image(tmp_path / "source.png")
    cache = ThumbnailCache(tmp_path / "cache")
    sha256 = "b" * 64
    first = cache.get_or_create(source, sha256, 96)
    assert first is not None
    before = first.stat().st_mtime_ns
    source.unlink()
    second = cache.get_or_create(source, sha256, 96)
    assert second == first
    assert second is not None
    assert second.stat().st_mtime_ns == before


def test_rejects_invalid_sha(tmp_path: Path) -> None:
    cache = ThumbnailCache(tmp_path / "cache")
    with pytest.raises(ValueError):
        cache.path_for("../escape", 128)


def test_clamps_dimension() -> None:
    assert clamp_dimension(1) == MIN_DIMENSION
    assert clamp_dimension(MAX_DIMENSION * 4) == MAX_DIMENSION
    assert clamp_dimension(300) == 300


def test_corrupt_source_returns_none(tmp_path: Path) -> None:
    source = tmp_path / "broken.png"
    source.write_text("not an image", encoding="utf-8")
    cache = ThumbnailCache(tmp_path / "cache")
    assert cache.get_or_create(source, "c" * 64, 128) is None


def test_pixel_ceiling_returns_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = save_image(tmp_path / "source.png")
    monkeypatch.setattr("src.thumbnails.cache.MAX_SOURCE_PIXELS", 10)
    cache = ThumbnailCache(tmp_path / "cache")
    assert cache.get_or_create(source, "d" * 64, 128) is None


def test_clear_removes_thumbnails(tmp_path: Path) -> None:
    source = save_image(tmp_path / "source.png")
    cache = ThumbnailCache(tmp_path / "cache")
    assert cache.get_or_create(source, "e" * 64, 64) is not None
    assert cache.get_or_create(source, "f" * 64, 64) is not None
    assert cache.clear() == 2
    assert cache.clear() == 0
