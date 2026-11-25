import colorsys

from src.contracts.models import ColorBucket, ColorProfile, ColorResult

NEUTRAL_SATURATION_MAX = 0.12
BLACK_LIGHTNESS_MAX = 0.12
WHITE_LIGHTNESS_MIN = 0.88
HUE_SECTORS = (
    (15.0, ColorBucket.RED),
    (45.0, ColorBucket.ORANGE),
    (75.0, ColorBucket.YELLOW),
    (105.0, ColorBucket.LIME),
    (135.0, ColorBucket.GREEN),
    (165.0, ColorBucket.TEAL),
    (195.0, ColorBucket.CYAN),
    (225.0, ColorBucket.BLUE),
    (255.0, ColorBucket.INDIGO),
    (285.0, ColorBucket.VIOLET),
    (315.0, ColorBucket.MAGENTA),
    (345.0, ColorBucket.PINK),
    (360.0, ColorBucket.RED),
)


def _parse_hex(value: str) -> tuple[float, float, float] | None:
    if len(value) != 7 or not value.startswith("#"):
        return None
    try:
        red = int(value[1:3], 16) / 255.0
        green = int(value[3:5], 16) / 255.0
        blue = int(value[5:7], 16) / 255.0
    except ValueError:
        return None
    return red, green, blue


def classify_hex(value: str) -> ColorBucket:
    channels = _parse_hex(value.lower())
    if channels is None:
        return ColorBucket.UNKNOWN
    _, lightness, saturation = colorsys.rgb_to_hls(*channels)
    if saturation <= NEUTRAL_SATURATION_MAX:
        if lightness <= BLACK_LIGHTNESS_MAX:
            return ColorBucket.BLACK
        if lightness >= WHITE_LIGHTNESS_MIN:
            return ColorBucket.WHITE
        return ColorBucket.GRAY
    hue = colorsys.rgb_to_hls(*channels)[0] * 360.0
    for boundary, bucket in HUE_SECTORS:
        if hue < boundary:
            return bucket
    return ColorBucket.RED


def classify_color(color: ColorResult) -> ColorBucket:
    if not isinstance(color, ColorProfile):
        return ColorBucket.UNKNOWN
    return classify_hex(color.dominant_hex)
