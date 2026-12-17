"""Image intake and derived copies. Encoding settings are fixed constants, so the same pixels always
give the same bytes: a regenerated copy is byte-identical to the first one."""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageOps

from plantnurse.services.common.constants import (
    JPEG_QUALITY,
    JPEG_SUBSAMPLING,
    MAX_IMAGE_PIXELS,
    PNG_COMPRESS_LEVEL,
)

PNG = "image/png"
JPEG = "image/jpeg"


class NotAnImage(ValueError):
    """The bytes do not decode as a picture."""


@dataclass(frozen=True)
class Encoded:
    data: bytes
    media_type: str
    width: int
    height: int


def _encode(img: Image.Image, media_type: str) -> bytes:
    out = io.BytesIO()
    if media_type == PNG:
        img.save(out, format="PNG", compress_level=PNG_COMPRESS_LEVEL, optimize=False)
    else:
        img.save(
            out,
            format="JPEG",
            quality=JPEG_QUALITY,
            subsampling=JPEG_SUBSAMPLING,
            optimize=False,
            progressive=False,
        )
    return out.getvalue()


def clean_original(data: bytes) -> Encoded:
    """Turn the EXIF orientation into pixels and drop every piece of metadata (EXIF with GPS, XMP,
    comments, colour profile): the pixels are copied into a fresh image before encoding."""
    try:
        with Image.open(io.BytesIO(data)) as opened:
            if opened.width * opened.height > MAX_IMAGE_PIXELS:
                raise NotAnImage  # the header says so: nothing is decoded
            media_type = PNG if opened.format == "PNG" else JPEG
            transparent = "transparency" in opened.info
            upright = ImageOps.exif_transpose(opened)
            upright.load()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise NotAnImage from None
    if media_type == PNG and (transparent or upright.mode in ("RGBA", "LA", "PA")):
        mode = "RGBA"
    else:
        mode = "RGB"
    flat = upright.convert(mode)
    fresh = Image.frombytes(mode, flat.size, flat.tobytes())
    return Encoded(_encode(fresh, media_type), media_type, fresh.size[0], fresh.size[1])


def derive(original: bytes, media_type: str, edge_px: int) -> Encoded:
    """The copy whose long edge is at most `edge_px`; never upscaled. An original that already
    fits is its own copy (no second lossy encode)."""
    with Image.open(io.BytesIO(original)) as img:
        img.load()
        width, height = img.size
        if max(width, height) <= edge_px:
            return Encoded(original, media_type, width, height)
        scale = edge_px / max(width, height)
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        small = img.resize(size, Image.Resampling.LANCZOS)
    return Encoded(_encode(small, media_type), media_type, size[0], size[1])


def dimensions(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as img:
        return img.size
