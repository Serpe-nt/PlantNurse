"""Deterministic test images: real PNG, JPEG and WebP bytes of any size, built with Pillow."""

from __future__ import annotations

import hashlib
import io
from typing import Literal

from PIL import Image, ImageDraw, ImageFont


def _encode(image: Image.Image, fmt: str) -> bytes:
    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


def good(
    size: tuple[int, int], seed: str = "", fmt: Literal["PNG", "JPEG", "WEBP"] = "PNG"
) -> bytes:
    """A varied picture (coloured blocks); different seeds give different bytes."""
    digest = hashlib.sha256(seed.encode()).digest()
    width, height = size
    image = Image.new("RGB", size, (digest[0], digest[1], digest[2]))
    draw = ImageDraw.Draw(image)
    for i in range(4):
        x0, y0 = (digest[3 + i] * width) // 300, (digest[8 + i] * height) // 300
        draw.rectangle(
            (x0, y0, x0 + width // 3, y0 + height // 3),
            fill=(255 - digest[12 + i], digest[16 + i], 255 - digest[20 + i]),
        )
    return _encode(image, fmt)


def uniform(size: tuple[int, int]) -> bytes:
    return _encode(Image.new("RGB", size, (120, 160, 90)), "PNG")


def two_tone(size: tuple[int, int], low: int, high: int) -> bytes:
    """The left half at one grey, the right half at another: luminance stdev is (high - low) / 2."""
    image = Image.new("L", size, low)
    ImageDraw.Draw(image).rectangle((size[0] // 2, 0, size[0], size[1]), fill=high)
    return _encode(image, "PNG")


def lettered(size: tuple[int, int]) -> bytes:
    """A pale picture with big drawn letters and digits: the output check cannot tell."""
    image = Image.new("RGB", size, (240, 236, 220))
    draw = ImageDraw.Draw(image)
    draw.text(
        (size[0] // 10, size[1] // 3),
        "WATERMARK 123",
        fill=(20, 20, 20),
        font=ImageFont.load_default(size=size[0] // 8),
    )
    return _encode(image, "PNG")
