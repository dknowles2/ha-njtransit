#!/usr/bin/env python3
"""Generate the brand icons under custom_components/njtransit/brand/.

Home Assistant serves local brand images for custom integrations straight from
that directory, so no pull request against home-assistant/brands is needed.

The artwork is NJ Transit's official "NJ" mark, rendered from
`njtransit_mark.svg`, an unmodified copy of the one in njtransit.com's own page
header (/figma-assets/header/logo-top.svg). It is their trademark, used here
only to identify the service; the README carries the disclaimer.

Run after changing anything here; the PNGs are committed:

    uv run python scripts/generate_brand.py
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageDraw

MARK = Path(__file__).parent / "njtransit_mark.svg"
BRAND_DIR = Path(__file__).parent.parent / "custom_components" / "njtransit" / "brand"

# Everything is drawn at 4x and downsampled, which is cheaper than antialiasing
# by hand and gives clean curves at both output sizes.
CANVAS = 2048
SIZES = (512, 256)

# NJ Transit's own two treatments: navy, sampled from njtransit.com's favicon,
# and reversed to white for dark backgrounds.
LIGHT_THEME_MARK = (26, 43, 87, 255)
DARK_THEME_MARK = (255, 255, 255, 255)
ERASE = (0, 0, 0, 0)

# Straight segments per Bezier curve. Plenty at 4x before downsampling.
CURVE_STEPS = 64

Point = tuple[float, float]


def flatten_path(data: str) -> list[Point]:
    """Turn one closed SVG path into polygon points.

    Handles only what the mark uses -- absolute M, L, H, V, C and Z with a
    single subpath -- and raises on anything else rather than misdrawing it.
    """
    points: list[Point] = []
    for command, arguments in re.findall(r"([A-DF-Za-df-z])([^A-DF-Za-df-z]*)", data):
        values = [
            float(number)
            for number in re.findall(r"-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?", arguments)
        ]
        if command == "Z":
            continue
        if command == "M" and not points and len(values) == 2:
            points.append((values[0], values[1]))
        elif command == "L" and len(values) % 2 == 0:
            points.extend(zip(values[::2], values[1::2], strict=True))
        elif command == "H":
            points.extend((x, points[-1][1]) for x in values)
        elif command == "V":
            points.extend((points[-1][0], y) for y in values)
        elif command == "C" and len(values) % 6 == 0:
            for i in range(0, len(values), 6):
                x0, y0 = points[-1]
                x1, y1, x2, y2, x3, y3 = values[i : i + 6]
                for step in range(1, CURVE_STEPS + 1):
                    t = step / CURVE_STEPS
                    u = 1 - t
                    a, b, c, d = u**3, 3 * u * u * t, 3 * u * t * t, t**3
                    points.append(
                        (
                            a * x0 + b * x1 + c * x2 + d * x3,
                            a * y0 + b * y1 + c * y2 + d * y3,
                        )
                    )
        else:
            raise ValueError(f"unsupported SVG path command: {command}{arguments}")
    return points


def draw_mark(color: tuple[int, int, int, int]) -> Image.Image:
    """Return the NJ Transit mark in one colour on a transparent field."""
    root = ElementTree.parse(MARK).getroot()
    _, _, width, height = (float(value) for value in root.attrib["viewBox"].split())
    scale = CANVAS / max(width, height)

    image = Image.new("RGBA", (CANVAS, CANVAS), ERASE)
    draw = ImageDraw.Draw(image)
    for path in root.iter("{http://www.w3.org/2000/svg}path"):
        points = flatten_path(path.attrib["d"])
        draw.polygon([(x * scale, y * scale) for x, y in points], fill=color)
    return image


def trim_to_square(image: Image.Image, margin: float = 0.02) -> Image.Image:
    """Crop to the glyph and re-centre it on a square field.

    The brands guidelines ask for images trimmed to minimize empty space, and
    drawing to fixed coordinates leaves more padding than intended. Cropping
    to the alpha bounding box makes the glyph fill the frame regardless of how
    the drawing code changes.
    """
    bbox = image.getbbox()
    if bbox is None:
        return image

    glyph = image.crop(bbox)
    side = int(max(glyph.size) * (1 + margin * 2))
    square = Image.new("RGBA", (side, side), ERASE)
    square.paste(
        glyph,
        ((side - glyph.width) // 2, (side - glyph.height) // 2),
    )
    return square


def write(image: Image.Image, name: str) -> None:
    """Downsample and write one icon at both supported sizes."""
    image = trim_to_square(image)
    for size in SIZES:
        suffix = "@2x" if size == 512 else ""
        path = BRAND_DIR / f"{name}{suffix}.png"
        resized = image.resize((size, size), Image.Resampling.LANCZOS)
        resized.save(path, "PNG", optimize=True)
        print(f"  {path.relative_to(BRAND_DIR.parent.parent.parent)} ({size}x{size})")


def main() -> None:
    """Generate every brand image."""
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    print("Writing brand images:")
    write(draw_mark(LIGHT_THEME_MARK), "icon")
    write(draw_mark(DARK_THEME_MARK), "dark_icon")


if __name__ == "__main__":
    main()
