"""The output check of art.md rule 11.

A result is rejected when it is empty or cannot be decoded as PNG, JPEG or WebP, when its aspect ratio
differs from that of its kind by more than 1 % or it is smaller than the kind's size in either dimension
(Meta treats the requested size as an aspect ratio only), or when it is nearly uniform (luminance
standard deviation under 4 of 255). An accepted result not already at the kind's size is centre-cropped
to the exact ratio and resized with Lanczos to a PNG (`fit_to_size`).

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


def _fits(width: int, height: int, expected: tuple[int, int]) -> bool:
    """Ratio within the tolerance (integer cross-multiplication) and not smaller in either dimension."""
    ew, eh = expected
    if width < ew or height < eh:
        return False
    return abs(width * eh - height * ew) <= C.ASPECT_TOLERANCE * height * ew


def fit_to_size(data: bytes, expected: tuple[int, int]) -> bytes:
    """PNG bytes at exactly `expected`: centre-crop to the exact ratio, then Lanczos. Deterministic."""
    ew, eh = expected
    with Image.open(io.BytesIO(data)) as opened:
        opened.load()
        image: Image.Image = opened
        if image.mode not in ("RGB", "RGBA", "L"):
            image = image.convert("RGBA" if image.has_transparency_data else "RGB")
        width, height = image.size
        if width * eh > height * ew:  # too wide
            crop_w, crop_h = round(height * ew / eh), height
        else:
            crop_w, crop_h = width, round(width * eh / ew)
        left, top = (width - crop_w) // 2, (height - crop_h) // 2
        out = image.resize(
            expected, Image.Resampling.LANCZOS, box=(left, top, left + crop_w, top + crop_h)
        )
        buffer = io.BytesIO()
        out.save(buffer, format="PNG")  # no metadata is carried over
        return buffer.getvalue()


def check_image(data: bytes, expected: tuple[int, int]) -> CheckedImage | None:
    """The detected image when it passes the check, else None."""
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            extension = C.EXTENSIONS.get(image.format or "")
            width, height = image.size
            if extension is None or not _fits(width, height, expected):  # before a full decode
                return None
            image.load()
            stdev = float(ImageStat.Stat(image.convert("L")).stddev[0])
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    if stdev < C.MIN_LUMINANCE_STDEV:
        return None
    return CheckedImage(extension, width, height)
