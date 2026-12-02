"""Deterministic test fixture bootstrap.

The suite is runnable from a clean clone: these fixtures are generated on
first use if the version-controlled copies are unavailable. Existing fixture
files are never overwritten.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, PngImagePlugin

INPUTS = Path(__file__).resolve().parent / "inputs"

_FIXTURE_NAMES = (
    "test.jpeg",
    "test.jpg",
    "test.png",
    "test.webp",
    "test_real.jpg",
    "test.pdf",
)


def _build_image(width: int, height: int, seed: int) -> Image.Image:
    """Create a deterministic textured image with copy/move-like structure."""
    image = Image.new("RGB", (width, height))
    pixels = image.load()
    for y in range(height):
        for x in range(width):
            texture = (
                int(28 * math.sin((x + seed) / 11.0))
                + int(24 * math.cos((y + seed) / 7.0))
                + ((x // 16) * (y // 16) * 7)
            ) % 256
            pixels[x, y] = (
                texture,
                (texture * 3 + seed) % 256,
                (255 - texture + seed) % 256,
            )

    draw = ImageDraw.Draw(image)
    patch = image.crop((seed % 80, seed % 60, seed % 80 + 96, seed % 60 + 72))
    image.paste(patch, (width // 2, height // 3))
    draw.rectangle((12, 12, 96, 40), fill=(220, 30, 60))
    draw.line((0, 0, width, height), fill=(255, 255, 255), width=2)
    return image


def _write_pdf(path: Path) -> None:
    """Create a one-page PDF with deterministic text for pipeline tests."""
    import fitz

    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 90), "L-FDIE deterministic test document", fontsize=18)
    page.insert_text((72, 130), "This PDF is generated for automated tests.", fontsize=11)
    page.insert_text((72, 150), "It contains stable, reproducible page content.", fontsize=11)
    document.save(str(path))
    document.close()


def ensure_inputs() -> Path:
    """Ensure all deterministic test fixtures exist and return their directory."""
    INPUTS.mkdir(parents=True, exist_ok=True)

    if not all((INPUTS / name).exists() for name in _FIXTURE_NAMES):
        image = _build_image(640, 480, 17)
        image.save(INPUTS / "test.jpeg", format="JPEG", quality=92)
        image.save(INPUTS / "test.jpg", format="JPEG", quality=88)
        png_info = PngImagePlugin.PngInfo()
        png_info.add_text("Comment", "L-FDIE deterministic test fixture")
        image.save(INPUTS / "test.png", format="PNG", pnginfo=png_info)
        image.save(INPUTS / "test.webp", format="WEBP", quality=90)
        _build_image(720, 540, 43).save(
            INPUTS / "test_real.jpg", format="JPEG", quality=91
        )
        _write_pdf(INPUTS / "test.pdf")

    return INPUTS
