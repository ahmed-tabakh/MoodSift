import hashlib
import os
from collections.abc import Iterator
from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field

from src.contracts.models import IndexedImageRecord

SUPPORTED_EXTENSIONS = frozenset(
    {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
)
PARTIAL_SUFFIXES = (
    ".part",
    ".partial",
    ".crdownload",
    ".download",
    ".opdownload",
    ".tmp",
    ".temp",
    ".filepart",
)
HASH_CHUNK_SIZE = 1_048_576
EXIF_ORIENTATION_TAG = 0x0112
SWAPPED_ORIENTATIONS = frozenset({5, 6, 7, 8})


class FileFingerprint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file_size_bytes: int = Field(ge=0)
    file_mtime_ms: int = Field(ge=0)


def is_hidden_name(name: str) -> bool:
    return name.startswith(".")


def is_partial_name(name: str) -> bool:
    lowered = name.lower()
    return (
        lowered.endswith(PARTIAL_SUFFIXES)
        or lowered.endswith("~")
        or lowered.startswith("~$")
    )


def _within(root: Path, candidate: Path) -> bool:
    try:
        return candidate.resolve().is_relative_to(root)
    except OSError:
        return False


def iter_image_paths(root: Path) -> Iterator[Path]:
    resolved_root = root.resolve()
    for current_root, dir_names, file_names in os.walk(resolved_root, followlinks=False):
        current = Path(current_root)
        dir_names[:] = sorted(
            name
            for name in dir_names
            if not is_hidden_name(name) and not is_partial_name(name)
        )
        for name in sorted(file_names):
            if is_hidden_name(name) or is_partial_name(name):
                continue
            path = current / name
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            if path.is_symlink() and not _within(resolved_root, path):
                continue
            if not path.is_file():
                continue
            yield path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(HASH_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def read_fingerprint(path: Path) -> FileFingerprint | None:
    try:
        info = path.stat()
    except OSError:
        return None
    return FileFingerprint(
        file_size_bytes=max(0, info.st_size),
        file_mtime_ms=max(0, info.st_mtime_ns // 1_000_000),
    )


def fingerprint_matches(record: IndexedImageRecord, fingerprint: FileFingerprint) -> bool:
    return (
        record.file_size_bytes == fingerprint.file_size_bytes
        and record.file_mtime_ms == fingerprint.file_mtime_ms
    )


def sha256_for_file(
    path: Path, existing: IndexedImageRecord | None
) -> tuple[FileFingerprint, str] | None:
    fingerprint = read_fingerprint(path)
    if fingerprint is None:
        return None
    if existing is not None and fingerprint_matches(existing, fingerprint):
        return fingerprint, existing.sha256
    try:
        return fingerprint, sha256_file(path)
    except OSError:
        return None


def file_mtime_ms(path: Path) -> int:
    fingerprint = read_fingerprint(path)
    if fingerprint is None:
        return 1
    return max(1, fingerprint.file_mtime_ms)


def _exif_orientation(image: Image.Image) -> int:
    try:
        exif = image.getexif()
    except (AttributeError, OSError, ValueError):
        return 1
    value = exif.get(EXIF_ORIENTATION_TAG, 1)
    return value if isinstance(value, int) else 1


def read_image_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with Image.open(path) as image:
            width, height = image.size
            orientation = _exif_orientation(image)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        return None
    if width <= 0 or height <= 0:
        return None
    if orientation in SWAPPED_ORIENTATIONS:
        return height, width
    return width, height
