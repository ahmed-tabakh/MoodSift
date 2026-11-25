#!/usr/bin/env python3
"""Generate synthetic benchmark images for testing."""

from pathlib import Path

from PIL import Image

IMAGES_DIR = Path(__file__).resolve().parents[1] / "benchmark" / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

SCENES = [
    ("mountain", [(100, 150, 200), (60, 100, 140), (140, 180, 220)]),
    ("beach", [(200, 220, 150), (100, 180, 200), (50, 150, 200)]),
    ("forest", [(60, 120, 60), (40, 100, 40), (80, 140, 80)]),
    ("city_night", [(30, 30, 50), (80, 50, 120), (100, 80, 60)]),
    ("desert", [(220, 180, 100), (200, 160, 80), (180, 140, 60)]),
    ("lake", [(80, 140, 180), (60, 120, 160), (100, 160, 200)]),
    ("waterfall", [(150, 180, 200), (100, 150, 180), (200, 220, 230)]),
    ("autumn", [(200, 120, 40), (180, 100, 30), (220, 140, 50)]),
    ("snow", [(230, 235, 240), (200, 210, 220), (180, 190, 200)]),
    ("tropical", [(60, 200, 140), (40, 180, 120), (80, 220, 160)]),
    ("car_red", [(200, 40, 40), (180, 30, 30), (160, 20, 20)]),
    ("flower_blue", [(80, 120, 200), (60, 100, 180), (100, 140, 220)]),
    ("butterfly_yellow", [(240, 220, 40), (220, 200, 30), (255, 240, 60)]),
    ("leaf_green", [(60, 160, 60), (40, 140, 40), (80, 180, 80)]),
    ("cat_white", [(240, 240, 240), (220, 220, 220), (200, 200, 200)]),
    ("dark_moody", [(20, 20, 30), (40, 30, 50), (10, 10, 20)]),
    ("bright_vivid", [(255, 200, 100), (200, 255, 150), (150, 200, 255)]),
    ("golden_hour", [(255, 180, 80), (240, 160, 60), (220, 140, 40)]),
    ("cool_blue", [(60, 100, 180), (40, 80, 160), (80, 120, 200)]),
    ("minimalist_white", [(245, 245, 245), (230, 230, 230), (220, 220, 220)]),
    ("misty", [(160, 170, 180), (140, 150, 160), (120, 130, 140)]),
    ("canyon", [(180, 100, 60), (160, 80, 40), (200, 120, 70)]),
    ("rainbow", [
        (255, 0, 0), (255, 127, 0), (255, 255, 0),
        (0, 255, 0), (0, 0, 255), (75, 0, 130), (148, 0, 211)
    ]),
    ("vintage_car", [(100, 80, 60), (80, 60, 40), (120, 100, 80)]),
    ("architecture", [(150, 150, 160), (120, 120, 130), (180, 180, 190)]),
    ("starry", [(10, 10, 30), (5, 5, 20), (30, 30, 50)]),
    ("dog", [(200, 160, 100), (180, 140, 80), (160, 120, 60)]),
    ("ocean", [(40, 100, 160), (30, 80, 140), (60, 120, 180)]),
    ("city_lights", [(20, 20, 30), (100, 50, 150), (80, 30, 100)]),
]

RESOLUTIONS = [
    (5120, 2160),
    (3840, 2160),
    (2560, 1440),
    (1920, 1080),
    (1080, 1920),
    (2560, 1080),
    (3440, 1440),
    (1440, 1440),
]

def generate_image(name: str, width: int, height: int, colors: list[tuple[int, int, int]]) -> Path:
    img = Image.new("RGB", (width, height))
    pixels = img.load()
    
    if len(colors) == 1:
        for y in range(height):
            for x in range(width):
                pixels[x, y] = colors[0]
    elif len(colors) == 2:
        for y in range(height):
            ratio = y / height
            r = int(colors[0][0] * (1 - ratio) + colors[1][0] * ratio)
            g = int(colors[0][1] * (1 - ratio) + colors[1][1] * ratio)
            b = int(colors[0][2] * (1 - ratio) + colors[1][2] * ratio)
            for x in range(width):
                pixels[x, y] = (r, g, b)
    else:
        for y in range(height):
            for x in range(width):
                ratio_x = x / width
                ratio_y = y / height
                idx = int((ratio_x + ratio_y) * (len(colors) - 1) / 2)
                idx = max(0, min(idx, len(colors) - 1))
                pixels[x, y] = colors[idx]
    
    path = IMAGES_DIR / f"{name}.jpg"
    img.save(path, quality=85)
    return path

def main():
    for f in IMAGES_DIR.glob("*.jpg"):
        f.unlink()
    
    count = 0
    for scene_name, colors in SCENES:
        for width, height in RESOLUTIONS:
            if count >= 300:
                break
            name = f"{count:03d}_{scene_name}_{width}x{height}"
            generate_image(name, width, height, colors)
            count += 1
        if count >= 300:
            break
    
    print(f"Generated {count} images in {IMAGES_DIR}")

if __name__ == "__main__":
    main()