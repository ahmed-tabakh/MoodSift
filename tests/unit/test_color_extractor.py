from pathlib import Path

from PIL import Image

from src.color_extractor.extractor import PillowColorExtractor
from src.contracts.models import (
    AnalysisError,
    BrightnessLevel,
    ColorExtractionFailed,
    ColorProfile,
    SaturationLevel,
    TemperatureLevel,
)


def save_image(path: Path, color: tuple[int, int, int], mode: str = "RGB") -> Path:
    image = Image.new(mode, (64, 64), color)
    image.save(path)
    return path


def test_red_image_is_dark_warm_and_vibrant(tmp_path: Path) -> None:
    path = save_image(tmp_path / "red.png", (255, 0, 0))
    result = PillowColorExtractor().extract_profile(path)
    assert isinstance(result, ColorProfile)
    assert result.dominant_hex == "#ff0000"
    assert result.brightness == BrightnessLevel.DARK
    assert result.temperature == TemperatureLevel.WARM
    assert result.saturation == SaturationLevel.VIBRANT


def test_white_image_is_bright_and_muted(tmp_path: Path) -> None:
    path = save_image(tmp_path / "white.png", (255, 255, 255))
    result = PillowColorExtractor().extract_profile(path)
    assert isinstance(result, ColorProfile)
    assert result.dominant_hex == "#ffffff"
    assert result.brightness == BrightnessLevel.BRIGHT
    assert result.temperature == TemperatureLevel.NEUTRAL
    assert result.saturation == SaturationLevel.MUTED


def test_blue_image_is_cool(tmp_path: Path) -> None:
    path = save_image(tmp_path / "blue.png", (0, 0, 255))
    result = PillowColorExtractor().extract_profile(path)
    assert isinstance(result, ColorProfile)
    assert result.temperature == TemperatureLevel.COOL


def test_transparent_image_is_flattened(tmp_path: Path) -> None:
    path = save_image(tmp_path / "transparent.png", (0, 0, 0, 0), mode="RGBA")
    result = PillowColorExtractor().extract_profile(path)
    assert isinstance(result, ColorProfile)
    assert result.dominant_hex == "#808080"


def test_missing_file_returns_failure(tmp_path: Path) -> None:
    result = PillowColorExtractor().extract_profile(tmp_path / "missing.png")
    assert isinstance(result, ColorExtractionFailed)
    assert result.error == AnalysisError.FILE_NOT_FOUND


def test_corrupt_file_returns_decode_failure(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.png"
    path.write_text("not an image", encoding="utf-8")
    result = PillowColorExtractor().extract_profile(path)
    assert isinstance(result, ColorExtractionFailed)
    assert result.error == AnalysisError.DECODE_FAILED


def test_pixel_ceiling_returns_decompression_failure(tmp_path: Path) -> None:
    path = save_image(tmp_path / "small.png", (0, 255, 0))
    result = PillowColorExtractor(max_pixels=1).extract_profile(path)
    assert isinstance(result, ColorExtractionFailed)
    assert result.error == AnalysisError.DECOMPRESSION_BOMB
