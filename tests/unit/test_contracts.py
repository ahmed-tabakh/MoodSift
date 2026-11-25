from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from src.contracts.models import (
    BBox,
    BrightnessLevel,
    ColorBucket,
    ColorExtractionFailed,
    ColorProfile,
    ColorResult,
    EmbeddingRecord,
    IndexedImageRecord,
    LibraryRoot,
    MetadataOnlyAnalysis,
    Orientation,
    ResolutionClass,
    SaturationLevel,
    SceneTag,
    TagSource,
    TemperatureLevel,
    VectorHit,
    VisionAnalysisSuccess,
)


def make_color() -> ColorProfile:
    return ColorProfile(
        dominant_hex="#101010",
        palette_hex=("#101010", "#202020"),
        brightness=BrightnessLevel.DARK,
        temperature=TemperatureLevel.COOL,
        saturation=SaturationLevel.MUTED,
    )


def make_record() -> IndexedImageRecord:
    return IndexedImageRecord(
        id=uuid4(),
        root_id=uuid4(),
        sha256="a" * 64,
        file_path="/library/image.jpg",
        width=100,
        height=100,
        orientation=Orientation.SQUARE,
        resolution_class=ResolutionClass.BELOW_1080P,
        color_bucket=ColorBucket.UNKNOWN,
        file_size_bytes=1000,
        file_mtime_ms=1,
        color=make_color(),
        analysis=VisionAnalysisSuccess(
            reasoning="a laptop on a desk",
            objects=(),
            scene_tags=(SceneTag(tag="office", score=0.9),),
            model_version="test-v1",
        ),
        metadata_tags=(SceneTag(tag="desk", score=1.0),),
        indexed_at_ms=1,
    )


def test_bbox_requires_ordered_coordinates() -> None:
    with pytest.raises(ValidationError):
        BBox(x1=10.0, y1=0.0, x2=5.0, y2=10.0)


def test_color_profile_normalizes_hex_and_requires_dominant_in_palette() -> None:
    profile = ColorProfile(
        dominant_hex="#AABBCC",
        palette_hex=("#AABBCC", "#112233"),
        brightness=BrightnessLevel.MEDIUM,
        temperature=TemperatureLevel.NEUTRAL,
        saturation=SaturationLevel.BALANCED,
    )
    assert profile.dominant_hex == "#aabbcc"
    assert profile.palette_hex == ("#aabbcc", "#112233")

    with pytest.raises(ValidationError):
        ColorProfile(
            dominant_hex="#000000",
            palette_hex=("#111111",),
            brightness=BrightnessLevel.DARK,
            temperature=TemperatureLevel.NEUTRAL,
            saturation=SaturationLevel.MUTED,
        )


def test_color_profile_rejects_duplicate_palette_entries() -> None:
    with pytest.raises(ValidationError):
        ColorProfile(
            dominant_hex="#111111",
            palette_hex=("#111111", "#111111"),
            brightness=BrightnessLevel.DARK,
            temperature=TemperatureLevel.NEUTRAL,
            saturation=SaturationLevel.MUTED,
        )


def test_color_result_discriminates_failure() -> None:
    adapter: TypeAdapter[ColorResult] = TypeAdapter(ColorResult)
    result = adapter.validate_python({"status": "failed", "error": "decode_failed"})
    assert isinstance(result, ColorExtractionFailed)


def test_embedding_dimensions_must_match() -> None:
    with pytest.raises(ValidationError):
        EmbeddingRecord(
            sha256="a" * 64,
            model_version="clip-v1",
            dimensions=3,
            vector=(1.0, 2.0),
        )


def test_metadata_only_requires_tags_and_sources() -> None:
    with pytest.raises(ValidationError):
        MetadataOnlyAnalysis(
            scene_tags=(),
            sources=(TagSource.FILENAME,),
            fallback_reason="model_load_failed",
        )

    with pytest.raises(ValidationError):
        MetadataOnlyAnalysis(
            scene_tags=(SceneTag(tag="desk", score=1.0),),
            sources=(),
            fallback_reason="model_load_failed",
        )


def test_record_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        IndexedImageRecord(
            id=uuid4(),
            root_id=uuid4(),
            sha256="a" * 64,
            file_path="/library/image.jpg",
            width=100,
            height=100,
            file_size_bytes=1000,
            file_mtime_ms=1,
            color=make_color(),
            analysis=MetadataOnlyAnalysis(
                scene_tags=(SceneTag(tag="desk", score=1.0),),
                sources=(TagSource.FILENAME,),
                fallback_reason="model_load_failed",
            ),
            metadata_tags=(SceneTag(tag="desk", score=1.0),),
            indexed_at_ms=1,
            unexpected=True,
        )


def test_record_is_frozen() -> None:
    record = make_record()
    with pytest.raises(ValidationError):
        record.is_favorite = True


def test_vector_hit_score_is_bounded() -> None:
    with pytest.raises(ValidationError):
        VectorHit(sha256="a" * 64, score=1.5)


def test_library_root_allows_unknown_device() -> None:
    root = LibraryRoot(
        id=uuid4(),
        root_path="/library",
        is_available=True,
        last_scanned_ms=0,
    )
    assert root.device_id is None
