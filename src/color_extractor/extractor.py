import io
import warnings
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageOps, UnidentifiedImageError

from src.contracts.models import (
    AnalysisError,
    BrightnessLevel,
    ColorExtractionFailed,
    ColorProfile,
    ColorResult,
    SaturationLevel,
    TemperatureLevel,
)

MAX_PIXELS = 40_000_000
PALETTE_SIZE = 5
PALETTE_SAMPLE_DIM = 256
NEUTRAL_BACKGROUND = (128, 128, 128, 255)
DARK_MAX_LUMINANCE = 0.33
BRIGHT_MIN_LUMINANCE = 0.66
WARM_MIN_RED_BLUE_DELTA = 15.0
COOL_MAX_RED_BLUE_DELTA = -15.0
MUTED_MAX_SATURATION = 0.20
VIBRANT_MIN_SATURATION = 0.50


def _failed(error: AnalysisError) -> ColorExtractionFailed:
    return ColorExtractionFailed(error=error)


class PillowColorExtractor:
    def __init__(self, max_pixels: int = MAX_PIXELS) -> None:
        self._max_pixels = max_pixels

    def extract_profile(self, image_path: Path) -> ColorResult:
        if not image_path.exists():
            return _failed(AnalysisError.FILE_NOT_FOUND)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(image_path) as opened:
                    width, height = opened.size
                    if width * height > self._max_pixels:
                        return _failed(AnalysisError.DECOMPRESSION_BOMB)
                    opened.load()
                    oriented = ImageOps.exif_transpose(opened)
                    rgb = self._to_srgb(oriented)
                    return self._profile(rgb)
        except Image.DecompressionBombError:
            return _failed(AnalysisError.DECOMPRESSION_BOMB)
        except Image.DecompressionBombWarning:
            return _failed(AnalysisError.DECOMPRESSION_BOMB)
        except PermissionError:
            return _failed(AnalysisError.PERMISSION_DENIED)
        except FileNotFoundError:
            return _failed(AnalysisError.FILE_NOT_FOUND)
        except UnidentifiedImageError:
            return _failed(AnalysisError.DECODE_FAILED)
        except OSError:
            return _failed(AnalysisError.IO_ERROR)
        except ValueError:
            return _failed(AnalysisError.DECODE_FAILED)

    def _to_srgb(self, image: Image.Image) -> Image.Image:
        flattened = self._flatten(image)
        icc_profile = flattened.info.get("icc_profile")
        if not isinstance(icc_profile, bytes):
            return flattened.convert("RGB")
        try:
            source = ImageCms.ImageCmsProfile(io.BytesIO(icc_profile))
            target = ImageCms.createProfile("sRGB")
            converted = ImageCms.profileToProfile(flattened, source, target, outputMode="RGB")
            if converted is None:
                return flattened.convert("RGB")
            return converted
        except (ImageCms.PyCMSError, OSError, ValueError):
            return flattened.convert("RGB")

    def _flatten(self, image: Image.Image) -> Image.Image:
        has_alpha = image.mode in ("RGBA", "LA") or (
            image.mode == "P" and "transparency" in image.info
        )
        if not has_alpha:
            return image
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, NEUTRAL_BACKGROUND)
        return Image.alpha_composite(background, rgba).convert("RGB")

    def _profile(self, image: Image.Image) -> ColorResult:
        sample = image.copy()
        sample.thumbnail((PALETTE_SAMPLE_DIM, PALETTE_SAMPLE_DIM), Image.Resampling.LANCZOS)
        quantized = sample.quantize(colors=PALETTE_SIZE, method=Image.Quantize.MEDIANCUT)
        colors = quantized.getcolors()
        palette = quantized.getpalette()
        if colors is None or palette is None:
            return _failed(AnalysisError.DECODE_FAILED)
        ordered = sorted(colors, key=lambda item: item[0], reverse=True)
        palette_hex: list[str] = []
        for _, raw_index in ordered:
            if not isinstance(raw_index, int):
                continue
            offset = raw_index * 3
            red, green, blue = palette[offset : offset + 3]
            value = f"#{red:02x}{green:02x}{blue:02x}"
            if value not in palette_hex:
                palette_hex.append(value)
            if len(palette_hex) == PALETTE_SIZE:
                break
        if not palette_hex:
            return _failed(AnalysisError.DECODE_FAILED)
        pixels = np.asarray(sample, dtype=np.float32)
        red_mean = float(pixels[:, :, 0].mean())
        green_mean = float(pixels[:, :, 1].mean())
        blue_mean = float(pixels[:, :, 2].mean())
        luminance = (0.2126 * red_mean + 0.7152 * green_mean + 0.0722 * blue_mean) / 255.0
        delta = red_mean - blue_mean
        maximum = pixels.max(axis=2)
        minimum = pixels.min(axis=2)
        denominator = np.where(maximum > 0.0, maximum, 1.0)
        saturation = float(np.mean((maximum - minimum) / denominator))
        return ColorProfile(
            dominant_hex=palette_hex[0],
            palette_hex=tuple(palette_hex),
            brightness=self._brightness(luminance),
            temperature=self._temperature(delta),
            saturation=self._saturation(saturation),
        )

    def _brightness(self, luminance: float) -> BrightnessLevel:
        if luminance < DARK_MAX_LUMINANCE:
            return BrightnessLevel.DARK
        if luminance > BRIGHT_MIN_LUMINANCE:
            return BrightnessLevel.BRIGHT
        return BrightnessLevel.MEDIUM

    def _temperature(self, delta: float) -> TemperatureLevel:
        if delta > WARM_MIN_RED_BLUE_DELTA:
            return TemperatureLevel.WARM
        if delta < COOL_MAX_RED_BLUE_DELTA:
            return TemperatureLevel.COOL
        return TemperatureLevel.NEUTRAL

    def _saturation(self, saturation: float) -> SaturationLevel:
        if saturation < MUTED_MAX_SATURATION:
            return SaturationLevel.MUTED
        if saturation > VIBRANT_MIN_SATURATION:
            return SaturationLevel.VIBRANT
        return SaturationLevel.BALANCED
