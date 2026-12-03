"""Rasteriser: draws a Spec with Pillow and returns PNG bytes. No layout logic lives here.

Everything is drawn at SUPERSAMPLE times the size and shrunk with a fixed filter, with the bundled fonts
only, so the same Spec and the same source images always give the same bytes (render.md rule 2).
"""

from __future__ import annotations

import io
from collections.abc import Mapping
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError

from plantnurse.domain.render import PlaceholderRef
from plantnurse.render import theme
from plantnurse.render.constants import PNG_COMPRESS_LEVEL, SUPERSAMPLE
from plantnurse.render.layout import (
    Box,
    Ellipse,
    ImageSlot,
    Line,
    Polygon,
    Rect,
    Spec,
    Text,
    _font,
)

type Sources = Mapping[str, bytes | Path]  # image bytes (or a file) by the sha256 of the image

_S = SUPERSAMPLE


def _scaled(box: Box) -> tuple[float, float, float, float]:
    return (box.x0 * _S, box.y0 * _S, box.x1 * _S - 1, box.y1 * _S - 1)


def _open(source: bytes | Path) -> Image.Image | None:
    try:
        raw = source if isinstance(source, bytes) else source.read_bytes()
        image = Image.open(io.BytesIO(raw))
        image.load()
        return ImageOps.exif_transpose(image).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return None  # an unreadable image leaves its slot empty


def _paste(canvas: Image.Image, slot: ImageSlot, sources: Sources) -> None:
    x0, y0, x1, y1 = _scaled(slot.box)
    size = (round(x1 - x0 + 1), round(y1 - y0 + 1))
    if isinstance(slot.ref, PlaceholderRef):
        return  # the layout drew the placeholder as shapes
    source = sources.get(slot.ref.sha256)
    image = _open(source) if source is not None else None
    if image is None:
        return
    fitted = ImageOps.fit(image, size, Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    mask = None
    if slot.radius:
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, size[0] - 1, size[1] - 1), slot.radius * _S, fill=255
        )
    canvas.paste(fitted, (round(x0), round(y0)), mask)


def rasterise(spec: Spec, sources: Sources) -> bytes:
    canvas = Image.new("RGB", (spec.width * _S, spec.height * _S), spec.background[:3])
    draw = ImageDraw.Draw(canvas, "RGBA")
    for item in spec.items:
        if isinstance(item, Rect):
            box = _scaled(item.box)
            if item.radius:
                draw.rounded_rectangle(
                    box,
                    item.radius * _S,
                    fill=item.fill,
                    outline=item.outline,
                    width=item.outline_width * _S,
                )
            else:
                draw.rectangle(
                    box, fill=item.fill, outline=item.outline, width=item.outline_width * _S
                )
        elif isinstance(item, Ellipse):
            draw.ellipse(
                _scaled(item.box),
                fill=item.fill,
                outline=item.outline,
                width=item.outline_width * _S,
            )
        elif isinstance(item, Line):
            pts = [(x * _S, y * _S) for x, y in item.points]
            draw.line(pts, fill=item.color, width=item.width * _S, joint="curve")
            if item.width >= 4:  # round caps so thick strokes join without gaps
                r = item.width * _S / 2
                for x, y in (pts[0], pts[-1]):
                    draw.ellipse((x - r, y - r, x + r, y + r), fill=item.color)
        elif isinstance(item, Polygon):
            draw.polygon([(x * _S, y * _S) for x, y in item.points], fill=item.fill)
        elif isinstance(item, ImageSlot):
            _paste(canvas, item, sources)
            draw = ImageDraw.Draw(canvas, "RGBA")
        elif isinstance(item, Text):
            font = _font(item.size, item.bold)
            draw.text(
                (item.box.x0 * _S, item.box.y0 * _S),
                item.text,
                font=font,
                fill=item.color,
                anchor="la",
            )
    final = canvas.resize((spec.width, spec.height), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    final.save(out, format="PNG", compress_level=PNG_COMPRESS_LEVEL, optimize=False)
    return out.getvalue()


__all__ = ["Sources", "rasterise", "theme"]
