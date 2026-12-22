#!/usr/bin/env python3
"""Generate the brand icons under custom_components/njtransit/brand/.

Home Assistant serves the brand images of a custom integration directly from
that directory. So we do not need a pull request to home-assistant/brands.

The image is NJ Transit's official "NJ" logo, drawn from
`njtransit_mark.svg`. That file is an unchanged copy of the logo in the page
header of njtransit.com (/figma-assets/header/logo-top.svg). It is their
trademark. We use it only to identify the service. The README has the
disclaimer.

Run this after you change something here. The PNG files are committed:

    uv run python scripts/generate_brand.py
"""

from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageDraw

MARK = Path(__file__).parent / "njtransit_mark.svg"
BRAND_DIR = Path(__file__).parent.parent / "custom_components" / "njtransit" / "brand"

# We draw at 4x size and then make the image smaller. This is easier than
# antialiasing by hand, and gives smooth curves at both output sizes.
CANVAS = 2048
SIZES = (512, 256)

# NJ Transit's two versions of the logo: navy (the color of njtransit.com's
# favicon), and white for dark backgrounds.
LIGHT_THEME_MARK = (26, 43, 87, 255)
DARK_THEME_MARK = (255, 255, 255, 255)
ERASE = (0, 0, 0, 0)

# Straight segments for each Bezier curve. This is more than enough at 4x.
CURVE_STEPS = 64

Point = tuple[float, float]


def flatten_path(data: str) -> list[Point]:
    """Turn one closed SVG path into polygon points.

    This reads only what the logo uses: absolute M, L, H, V, C and Z, with
    one subpath. For all other commands it raises an error, so that it never
    draws the logo incorrectly.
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
    """Return the NJ Transit logo in one color on a transparent background."""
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
    """Crop to the logo and put it in the center of a square background.

    The brands guidelines ask for images with as little empty space as
    possible. Drawing at fixed coordinates gives more empty space than we
    want. When we crop to the bounding box of the alpha channel, the logo
    fills the image, also if the drawing code changes.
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
    """Make one icon smaller and write it at the two supported sizes."""
    image = trim_to_square(image)
    for size in SIZES:
        suffix = "@2x" if size == 512 else ""
        path = BRAND_DIR / f"{name}{suffix}.png"
        resized = image.resize((size, size), Image.Resampling.LANCZOS)
        resized.save(path, "PNG", optimize=True)
        print(f"  {path.relative_to(BRAND_DIR.parent.parent.parent)} ({size}x{size})")


def main() -> None:
    """Make all the brand images."""
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    print("Writing brand images:")
    write(draw_mark(LIGHT_THEME_MARK), "icon")
    write(draw_mark(DARK_THEME_MARK), "dark_icon")


if __name__ == "__main__":
    main()
