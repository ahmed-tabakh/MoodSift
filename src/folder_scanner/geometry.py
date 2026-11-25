from src.contracts.models import Orientation, ResolutionClass

ULTRAWIDE_MIN_RATIO = 2.0
LANDSCAPE_MIN_RATIO = 1.05
SQUARE_MIN_RATIO = 0.95
UHD_4K_MIN_PIXELS = 8_294_400
QHD_2K_MIN_PIXELS = 3_686_400
FHD_1080P_MIN_PIXELS = 2_073_600


def classify_orientation(width: int, height: int) -> Orientation:
    ratio = width / height
    if ratio >= ULTRAWIDE_MIN_RATIO:
        return Orientation.ULTRAWIDE
    if ratio >= LANDSCAPE_MIN_RATIO:
        return Orientation.LANDSCAPE
    if ratio > SQUARE_MIN_RATIO:
        return Orientation.SQUARE
    return Orientation.PORTRAIT


def classify_resolution(width: int, height: int) -> ResolutionClass:
    pixels = width * height
    if pixels >= UHD_4K_MIN_PIXELS:
        return ResolutionClass.UHD_4K
    if pixels >= QHD_2K_MIN_PIXELS:
        return ResolutionClass.QHD_2K
    if pixels >= FHD_1080P_MIN_PIXELS:
        return ResolutionClass.FHD_1080P
    return ResolutionClass.BELOW_1080P
