"""The output check of art.md rule 11.

A result is rejected when it is empty or cannot be decoded as PNG, JPEG or WebP, when its size is not
the size of its kind, or when it is nearly uniform (luminance standard deviation under 4 of 255).

The check CANNOT see stray lettering, watermarks or unsuitable content: a picture with drawn letters
passes it. That is why every generated asset waits as pending until the admin approves it.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageStat

from plantnurse.art import constants as C


@dataclass(frozen=True)
class CheckedImage:
    extension: str  # png, jpg or webp, by detected format
    width: int
    height: int


def check_image(data: bytes, expected: tuple[int, int]) -> CheckedImage | None:
    """The detected image when it passes the check, else None."""
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            extension = C.EXTENSIONS.get(image.format or "")
            if extension is None or image.size != expected:  # size first: no full decode of a bomb
                return None
            image.load()
            stdev = float(ImageStat.Stat(image.convert("L")).stddev[0])
            width, height = image.size
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    if stdev < C.MIN_LUMINANCE_STDEV:
        return None
    return CheckedImage(extension, width, height)
