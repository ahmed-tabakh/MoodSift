import os
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image

from src.contracts.models import (
    AnalysisError,
    BrightnessLevel,
    ColorBucket,
    ColorProfile,
    IndexedImageRecord,
    MetadataOnlyAnalysis,
    Orientation,
    ResolutionClass,
    SaturationLevel,
    SceneTag,
    TagSource,
    TemperatureLevel,
)
from src.folder_scanner.metadata import (
    build_metadata_analysis,
    extract_metadata_tags,
    metadata_sources,
)
from src.folder_scanner.picker import resolve_manual_path
from src.folder_scanner.scanner import (
    fingerprint_matches,
    iter_image_paths,
    read_fingerprint,
    sha256_file,
    sha256_for_file,
)


def save_image(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), (10, 20, 30)).save(path)
    return path


def make_record(path: Path, sha256: str) -> IndexedImageRecord:
    info = path.stat()
    return IndexedImageRecord(
        id=uuid4(),
        root_id=uuid4(),
        sha256=sha256,
        file_path=str(path),
        width=8,
        height=8,
        orientation=Orientation.SQUARE,
        resolution_class=ResolutionClass.BELOW_1080P,
        color_bucket=ColorBucket.UNKNOWN,
        file_size_bytes=max(1, info.st_size),
        file_mtime_ms=max(1, info.st_mtime_ns // 1_000_000),
        color=ColorProfile(
            dominant_hex="#0a141e",
            palette_hex=("#0a141e",),
            brightness=BrightnessLevel.DARK,
            temperature=TemperatureLevel.COOL,
            saturation=SaturationLevel.MUTED,
        ),
        analysis=MetadataOnlyAnalysis(
            scene_tags=(SceneTag(tag="image", score=1.0),),
            sources=(TagSource.FILENAME,),
            fallback_reason=AnalysisError.MODEL_LOAD_FAILED,
        ),
        metadata_tags=(SceneTag(tag="image", score=1.0),),
        indexed_at_ms=1,
    )


def test_skips_hidden_and_partial_entries(tmp_path: Path) -> None:
    visible = save_image(tmp_path / "visible.png")
    save_image(tmp_path / ".hidden.png")
    (tmp_path / "download.png.part").write_bytes(b"partial")
    (tmp_path / "notes.txt").write_text("not an image", encoding="utf-8")
    hidden_dir = tmp_path / ".cache"
    save_image(hidden_dir / "nested.png")
    partial_dir = tmp_path / "incoming.crdownload"
    save_image(partial_dir / "nested.png")
    assert list(iter_image_paths(tmp_path)) == [visible]


def test_walks_nested_directories_in_order(tmp_path: Path) -> None:
    first = save_image(tmp_path / "a" / "one.png")
    second = save_image(tmp_path / "b" / "two.jpg")
    third = save_image(tmp_path / "three.webp")
    assert list(iter_image_paths(tmp_path)) == [third, first, second]


def test_rejects_symlink_escape(tmp_path: Path) -> None:
    library = tmp_path / "library"
    library.mkdir()
    outside = save_image(tmp_path / "outside" / "secret.png")
    link = library / "escape.png"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    assert list(iter_image_paths(library)) == []


def test_accepts_symlink_inside_root(tmp_path: Path) -> None:
    inner = save_image(tmp_path / "inner.png")
    link = tmp_path / "alias.png"
    try:
        os.symlink(inner, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    assert sorted(iter_image_paths(tmp_path)) == sorted([inner, link])


def test_missing_root_yields_nothing(tmp_path: Path) -> None:
    assert list(iter_image_paths(tmp_path / "absent")) == []


def test_sha256_for_file_reuses_unchanged_fingerprint(tmp_path: Path) -> None:
    path = save_image(tmp_path / "image.png")
    existing = make_record(path, "a" * 64)
    result = sha256_for_file(path, existing)
    assert result is not None
    fingerprint, sha256 = result
    assert sha256 == "a" * 64
    assert fingerprint_matches(existing, fingerprint)


def test_sha256_for_file_rehashes_changed_fingerprint(tmp_path: Path) -> None:
    path = save_image(tmp_path / "image.png")
    existing = make_record(path, "a" * 64)
    info = path.stat()
    os.utime(
        path,
        ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000),
    )
    result = sha256_for_file(path, existing)
    assert result is not None
    fingerprint, sha256 = result
    assert sha256 == sha256_file(path)
    assert not fingerprint_matches(existing, fingerprint)


def test_sha256_for_file_handles_missing_file(tmp_path: Path) -> None:
    assert sha256_for_file(tmp_path / "missing.png", None) is None
    assert read_fingerprint(tmp_path / "missing.png") is None


def test_resolve_manual_path_accepts_directory(tmp_path: Path) -> None:
    assert resolve_manual_path(str(tmp_path)) == tmp_path.resolve()


def test_resolve_manual_path_rejects_file_and_blank(tmp_path: Path) -> None:
    path = save_image(tmp_path / "image.png")
    assert resolve_manual_path(str(path)) is None
    assert resolve_manual_path("") is None


def test_metadata_tags_keep_semantic_tokens_only() -> None:
    tags = extract_metadata_tags(
        Path("/mnt/c/Users/me/Pictures/image_0042.jpg"), 1920, 1080
    )
    assert [tag.tag for tag in tags] == ["pictures"]
    sources = metadata_sources(Path("/mnt/c/Users/me/Pictures/image_0042.jpg"))
    assert TagSource.DIMENSIONS not in sources


def test_metadata_tags_keep_named_scenes() -> None:
    tags = extract_metadata_tags(Path("/wallpapers/sunset_alps.png"), 5120, 2160)
    assert {tag.tag for tag in tags} == {"sunset", "alps", "wallpapers"}


def test_metadata_falls_back_to_untagged() -> None:
    analysis = build_metadata_analysis(
        Path("/photo.png"), 100, 100, AnalysisError.MODEL_LOAD_FAILED
    )
    assert [tag.tag for tag in analysis.scene_tags] == ["untagged"]
    assert TagSource.NO_TAGS in analysis.sources
