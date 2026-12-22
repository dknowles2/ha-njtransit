"""The brand images shipped with the integration.

Home Assistant serves these directly from the integration directory. So a bad
file shows as a broken icon in the UI, not as a failed import. Only these
tests find a bad file that the script made.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

BRAND_DIR = Path(__file__).parent.parent / "custom_components" / "njtransit" / "brand"

# Filename -> required square size, from the home-assistant/brands spec.
EXPECTED = {
    "icon.png": 256,
    "icon@2x.png": 512,
    "dark_icon.png": 256,
    "dark_icon@2x.png": 512,
}


@pytest.mark.parametrize(("name", "size"), EXPECTED.items())
def test_icon_matches_the_brands_spec(name: str, size: int) -> None:
    """Each icon is a square PNG with the documented size."""
    path = BRAND_DIR / name
    assert path.is_file(), f"{name} is missing"

    with Image.open(path) as image:
        assert image.format == "PNG"
        assert image.size == (size, size), f"{name} is {image.size}"


@pytest.mark.parametrize("name", EXPECTED)
def test_icon_has_transparency(name: str) -> None:
    """The logo has one color, so the alpha channel holds its shape.

    Without transparency, the icon is only a square of one color.
    """
    with Image.open(BRAND_DIR / name) as image:
        assert image.mode == "RGBA"
        alpha = image.getchannel("A")
        assert alpha.getextrema() == (0, 255), f"{name} has no transparent pixels"


@pytest.mark.parametrize("name", EXPECTED)
def test_icon_is_trimmed(name: str) -> None:
    """The logo fills the image, as the brands guidelines require."""
    with Image.open(BRAND_DIR / name) as image:
        bbox = image.getbbox()
        assert bbox is not None, f"{name} is blank"

        height = image.size[1]
        # The logo is almost square, so after the crop it fills the height
        # and the width.
        used = (bbox[3] - bbox[1]) / height
        assert used > 0.9, f"{name} wastes {(1 - used):.0%} of its height"


def test_light_and_dark_differ() -> None:
    """If the dark version is the same as the light one, the script has a bug."""
    with (
        Image.open(BRAND_DIR / "icon.png") as light,
        Image.open(BRAND_DIR / "dark_icon.png") as dark,
    ):
        assert light.tobytes() != dark.tobytes()
