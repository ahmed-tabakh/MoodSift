import re
import warnings
from pathlib import Path
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")
MIN_DIMENSION = 64
MAX_DIMENSION = 1024
DEFAULT_DIMENSION = 320
MAX_SOURCE_PIXELS = 40_000_000
JPEG_QUALITY = 84


def clamp_dimension(value: int) -> int:
    return max(MIN_DIMENSION, min(MAX_DIMENSION, value))


class ThumbnailCache:
    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    def path_for(self, sha256: str, max_dimension: int) -> Path:
        if not SHA256_PATTERN.match(sha256):
            raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
        dimension = clamp_dimension(max_dimension)
        return self._cache_dir / sha256[:2] / f"{sha256}-{dimension}.jpg"

    def get_or_create(
        self, image_path: Path, sha256: str, max_dimension: int
    ) -> Path | None:
        target = self.path_for(sha256, max_dimension)
        if target.is_file():
            return target
        dimension = clamp_dimension(max_dimension)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f"{target.stem}-{uuid4().hex}.tmp")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(image_path) as opened:
                    if opened.width * opened.height > MAX_SOURCE_PIXELS:
                        return None
                    opened.load()
                    frame = ImageOps.exif_transpose(opened).convert("RGB")
            frame.thumbnail((dimension, dimension), Image.Resampling.LANCZOS)
            frame.save(temporary, format="JPEG", quality=JPEG_QUALITY, optimize=True)
            temporary.replace(target)
        except (
            UnidentifiedImageError,
            OSError,
            ValueError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ):
            temporary.unlink(missing_ok=True)
            return None
        return target

    def clear(self) -> int:
        if not self._cache_dir.exists():
            return 0
        removed = 0
        for path in sorted(self._cache_dir.rglob("*.jpg")):
            path.unlink(missing_ok=True)
            removed += 1
        return removed
