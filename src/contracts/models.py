from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal, TypeAlias
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AnalysisError(StrEnum):
    MODEL_LOAD_FAILED = "model_load_failed"
    DECODE_FAILED = "decode_failed"
    DECOMPRESSION_BOMB = "decompression_bomb"
    INFERENCE_TIMEOUT = "inference_timeout"
    INVALID_JSON = "invalid_json"
    SCHEMA_MISMATCH = "schema_mismatch"
    UNSUPPORTED_FORMAT = "unsupported_format"
    IO_ERROR = "io_error"
    PERMISSION_DENIED = "permission_denied"
    FILE_NOT_FOUND = "file_not_found"
    INTERNAL_ERROR = "internal_error"


class TagSource(StrEnum):
    FILENAME = "filename"
    FOLDER = "folder"
    DIMENSIONS = "dimensions"
    EXIF = "exif"
    NO_TAGS = "no_tags"


class BrightnessLevel(StrEnum):
    DARK = "dark"
    MEDIUM = "medium"
    BRIGHT = "bright"


class TemperatureLevel(StrEnum):
    WARM = "warm"
    NEUTRAL = "neutral"
    COOL = "cool"


class SaturationLevel(StrEnum):
    MUTED = "muted"
    BALANCED = "balanced"
    VIBRANT = "vibrant"


class Orientation(StrEnum):
    ULTRAWIDE = "ultrawide"
    LANDSCAPE = "landscape"
    SQUARE = "square"
    PORTRAIT = "portrait"


class ResolutionClass(StrEnum):
    UHD_4K = "4k_plus"
    QHD_2K = "2k"
    FHD_1080P = "1080p"
    BELOW_1080P = "below_1080p"


class ColorBucket(StrEnum):
    BLACK = "black"
    WHITE = "white"
    GRAY = "gray"
    RED = "red"
    ORANGE = "orange"
    YELLOW = "yellow"
    LIME = "lime"
    GREEN = "green"
    TEAL = "teal"
    CYAN = "cyan"
    BLUE = "blue"
    INDIGO = "indigo"
    VIOLET = "violet"
    MAGENTA = "magenta"
    PINK = "pink"
    UNKNOWN = "unknown"


class PickerUnavailableReason(StrEnum):
    NO_TK = "NO_TK"
    NO_DISPLAY = "NO_DISPLAY"
    NO_DIALOG_TOOL = "NO_DIALOG_TOOL"


class BBox(Contract):
    x1: float = Field(ge=0.0, le=1000.0)
    y1: float = Field(ge=0.0, le=1000.0)
    x2: float = Field(ge=0.0, le=1000.0)
    y2: float = Field(ge=0.0, le=1000.0)

    @model_validator(mode="after")
    def validate_ordered(self) -> "BBox":
        if self.x2 <= self.x1 or self.y2 <= self.y1:
            raise ValueError("Bounding box coordinates must be strictly ordered")
        return self


class DetectedObject(Contract):
    label: str = Field(min_length=1, max_length=64)
    score: float = Field(ge=0.0, le=1.0)
    bbox: BBox


class SceneTag(Contract):
    tag: str = Field(min_length=1, max_length=64)
    score: float = Field(ge=0.0, le=1.0)


class ColorProfile(Contract):
    status: Literal["extracted"] = "extracted"
    dominant_hex: str = Field(pattern=r"^#[0-9a-f]{6}$")
    palette_hex: tuple[str, ...] = Field(min_length=1, max_length=5)
    brightness: BrightnessLevel
    temperature: TemperatureLevel
    saturation: SaturationLevel

    @field_validator("dominant_hex", mode="before")
    @classmethod
    def normalize_dominant_hex(cls, value: object) -> object:
        if isinstance(value, str):
            return value.lower()
        return value

    @field_validator("palette_hex", mode="before")
    @classmethod
    def normalize_palette_hex(cls, value: object) -> object:
        if isinstance(value, (tuple, list)):
            return tuple(item.lower() if isinstance(item, str) else item for item in value)
        return value

    @model_validator(mode="after")
    def validate_palette(self) -> "ColorProfile":
        if self.dominant_hex not in self.palette_hex:
            raise ValueError("dominant_hex must be present in palette_hex")
        if len(set(self.palette_hex)) != len(self.palette_hex):
            raise ValueError("palette_hex entries must be unique")
        return self


class ColorExtractionFailed(Contract):
    status: Literal["failed"] = "failed"
    error: AnalysisError


ColorResult = Annotated[
    ColorProfile | ColorExtractionFailed,
    Field(discriminator="status"),
]


class VisionAnalysisSuccess(Contract):
    status: Literal["analyzed"] = "analyzed"
    reasoning: str = Field(min_length=1)
    objects: tuple[DetectedObject, ...]
    scene_tags: tuple[SceneTag, ...]
    model_version: str = Field(min_length=1)


class VisionAnalysisFailed(Contract):
    status: Literal["failed"] = "failed"
    error: AnalysisError


VisionAnalysisResult = Annotated[
    VisionAnalysisSuccess | VisionAnalysisFailed,
    Field(discriminator="status"),
]


class MetadataOnlyAnalysis(Contract):
    status: Literal["metadata_only"] = "metadata_only"
    scene_tags: tuple[SceneTag, ...] = Field(min_length=1)
    sources: tuple[TagSource, ...] = Field(min_length=1)
    fallback_reason: AnalysisError
    model_version: Literal["metadata-only-v1"] = "metadata-only-v1"


StoredAnalysis = Annotated[
    VisionAnalysisSuccess | MetadataOnlyAnalysis,
    Field(discriminator="status"),
]


class EmbeddingRecord(Contract):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    model_version: str = Field(min_length=1)
    dimensions: int = Field(gt=0)
    vector: tuple[float, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_dimensions(self) -> "EmbeddingRecord":
        if len(self.vector) != self.dimensions:
            raise ValueError("vector length must match dimensions")
        return self


class LibraryRoot(Contract):
    id: UUID
    root_path: str = Field(min_length=1)
    is_available: bool
    last_scanned_ms: int = Field(ge=0)
    device_id: str | None = None
    image_count: int = Field(ge=0, default=0)


class PickedFolder(Contract):
    status: Literal["picked"] = "picked"
    path: Path


class CancelledPick(Contract):
    status: Literal["cancelled"] = "cancelled"


class UnavailablePick(Contract):
    status: Literal["unavailable"] = "unavailable"
    reason: PickerUnavailableReason


PickerOutcome: TypeAlias = Annotated[
    PickedFolder | CancelledPick | UnavailablePick,
    Field(discriminator="status"),
]


class IndexedImageRecord(Contract):
    id: UUID
    root_id: UUID
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    file_path: str = Field(min_length=1)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    orientation: Orientation
    resolution_class: ResolutionClass
    color_bucket: ColorBucket
    file_size_bytes: int = Field(gt=0)
    file_mtime_ms: int = Field(gt=0)
    color: ColorResult
    analysis: StoredAnalysis
    metadata_tags: tuple[SceneTag, ...] = Field(min_length=0)
    manual_tags: tuple[str, ...] = ()
    is_favorite: bool = False
    indexed_at_ms: int = Field(gt=0)


class FileScanSkip(Contract):
    status: Literal["skipped"] = "skipped"
    file_path: str
    reason: Literal[
        "unchanged_fingerprint",
        "unsupported_extension",
        "root_unavailable",
        "hidden_file",
        "partial_file",
        "symlink_escape",
    ]


class FileScanIndexed(Contract):
    status: Literal["indexed"] = "indexed"
    record: IndexedImageRecord
    used_cached_analysis: bool
    upgraded: bool = False
    embedding_failed: bool = False


class FileScanFailed(Contract):
    status: Literal["failed"] = "failed"
    file_path: str
    error: AnalysisError


FileScanOutcome = Annotated[
    FileScanSkip | FileScanIndexed | FileScanFailed,
    Field(discriminator="status"),
]


class GalleryFilters(Contract):
    favorites_only: bool = False
    brightness: BrightnessLevel | None = None
    temperature: TemperatureLevel | None = None
    orientation: Orientation | None = None
    resolution_class: ResolutionClass | None = None
    color_bucket: ColorBucket | None = None
    root_id: UUID | None = None


class SearchHit(Contract):
    record: IndexedImageRecord
    relevance_score: float = Field(ge=0.0, le=1.0)
    matched_source: Literal["fts5", "vector", "hybrid", "recent_browse"]


class SearchPage(Contract):
    query: str
    hits: tuple[SearchHit, ...]
    limit: int = Field(gt=0)
    offset: int = Field(ge=0)


class ScanReport(Contract):
    root: LibraryRoot
    outcomes: tuple[FileScanOutcome, ...]
    indexed: int = Field(ge=0)
    upgraded: int = Field(ge=0)
    skipped: int = Field(ge=0)
    failed: int = Field(ge=0)
    removed: int = Field(ge=0)
    embedding_failures: int = Field(ge=0)


class BackfillReport(Contract):
    candidates: int = Field(ge=0)
    repaired: int = Field(ge=0)
    skipped_unavailable: int = Field(ge=0)
    failed: int = Field(ge=0)


class VectorHit(Contract):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    score: float = Field(ge=0.0, le=1.0)


class StoredPath(Contract):
    image_id: UUID
    file_path: str = Field(min_length=1)


class Collection(Contract):
    id: UUID
    name: str = Field(min_length=1, max_length=128)
    sha256_list: tuple[str, ...] = Field(default_factory=tuple)
    created_at_ms: int = Field(gt=0)


class SmartAlbum(Contract):
    id: UUID
    name: str = Field(min_length=1, max_length=128)
    filter_json: str = Field(min_length=1)
    filter_version: int = 1
    created_at_ms: int = Field(gt=0)


class ExportStatus(StrEnum):
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class ExportReport(Contract):
    status: ExportStatus
    total: int = Field(ge=0)
    copied: int = Field(ge=0)
    skipped: int = Field(ge=0)
    errors: dict[str, str] = Field(default_factory=dict)
