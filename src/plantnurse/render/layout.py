"""Layout specs: every text, shape and image slot of an image as plain data (render.md rule 13).

A renderer first builds a Spec with a Builder; raster.py only draws what the Spec lists. Tests assert on
the Spec: text content, boxes, overlap, bounds. Text is measured with the bundled font at the size the
rasteriser draws it, so a box is exactly the space the text takes.
"""

from __future__ import annotations

import math
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal

from PIL import ImageFont

from plantnurse.domain.render import ArtRef, PhotoRef, PlaceholderRef
from plantnurse.render import theme
from plantnurse.render.constants import FONT_BOLD, FONT_REGULAR, LINE_HEIGHT, SUPERSAMPLE
from plantnurse.render.theme import Color

Point = tuple[float, float]
Align = Literal["left", "center", "right"]
ImageRef = PhotoRef | ArtRef | PlaceholderRef
ELLIPSIS = "…"


def clean_text(text: str) -> str:
    """Whitespace and control characters (a newline in a renamed plant) become spaces; raqm cannot
    measure them. Text without any is returned unchanged."""
    return "".join(" " if c.isspace() or unicodedata.category(c) == "Cc" else c for c in text)


@dataclass(frozen=True)
class Box:
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def center(self) -> Point:
        return ((self.x0 + self.x1) / 2, (self.y0 + self.y1) / 2)

    def intersects(self, other: Box) -> bool:
        """True when the boxes share area; touching edges do not count."""
        return (
            self.x0 < other.x1 and other.x0 < self.x1 and self.y0 < other.y1 and other.y0 < self.y1
        )

    def inside(self, width: float, height: float) -> bool:
        return self.x0 >= 0 and self.y0 >= 0 and self.x1 <= width and self.y1 <= height


@dataclass(frozen=True)
class Text:
    text: str
    box: Box
    size: int
    color: Color
    bold: bool = False
    role: str = ""


@dataclass(frozen=True)
class Rect:
    box: Box
    fill: Color | None = None
    outline: Color | None = None
    outline_width: int = 0
    radius: int = 0
    role: str = ""


@dataclass(frozen=True)
class Ellipse:
    box: Box
    fill: Color | None = None
    outline: Color | None = None
    outline_width: int = 0
    role: str = ""


@dataclass(frozen=True)
class Line:
    points: tuple[Point, ...]
    color: Color
    width: int = 2
    role: str = ""


@dataclass(frozen=True)
class Polygon:
    points: tuple[Point, ...]
    fill: Color
    role: str = ""


@dataclass(frozen=True)
class ImageSlot:
    box: Box
    ref: ImageRef
    radius: int = 0
    role: str = ""


type Item = Text | Rect | Ellipse | Line | Polygon | ImageSlot


@dataclass
class Spec:
    width: int
    height: int
    background: Color
    items: list[Item] = field(default_factory=list)

    @property
    def texts(self) -> list[Text]:
        return [i for i in self.items if isinstance(i, Text)]

    @property
    def slots(self) -> list[ImageSlot]:
        return [i for i in self.items if isinstance(i, ImageSlot)]

    def of_role(self, role: str) -> list[Item]:
        return [i for i in self.items if getattr(i, "role", "") == role]

    def problems(self) -> list[str]:
        """Text boxes that leave the canvas or intersect another text box (render.md rule 13)."""
        found: list[str] = []
        texts = self.texts
        for t in texts:
            if not t.box.inside(self.width, self.height):
                found.append(f"outside: {t.text!r}")
        for i, a in enumerate(texts):
            for b in texts[i + 1 :]:
                if a.box.intersects(b.box):
                    found.append(f"overlap: {a.text!r} and {b.text!r}")
        return found


# -- measuring ----------------------------------------------------------------------------------


@lru_cache(maxsize=64)
def _font(size: int, bold: bool) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_BOLD if bold else FONT_REGULAR), size * SUPERSAMPLE)


def text_width(text: str, size: int, bold: bool = False) -> float:
    """Width in final pixels, measured at the size the rasteriser draws (supersampled, then shrunk)."""
    return float(_font(size, bold).getlength(clean_text(text))) / SUPERSAMPLE


def line_height(size: int) -> float:
    return math.ceil(size * LINE_HEIGHT)


def ellipsize(text: str, size: int, max_width: float, bold: bool = False) -> str:
    """The text, or its start with an ellipsis when it is wider than max_width."""
    text = clean_text(text)
    if text_width(text, size, bold) <= max_width:
        return text
    cut = text
    while cut and text_width(cut.rstrip() + ELLIPSIS, size, bold) > max_width:
        cut = cut[:-1]
    return cut.rstrip() + ELLIPSIS


def wrap(text: str, size: int, max_width: float, bold: bool = False) -> list[str]:
    """Greedy word wrap; a word wider than the line is broken by characters."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        while text_width(word, size, bold) > max_width and len(word) > 1:
            head = word
            while len(head) > 1 and text_width(head, size, bold) > max_width:
                head = head[:-1]
            if current:
                lines.append(current)
                current = ""
            lines.append(head)
            word = word[len(head) :]
        trial = f"{current} {word}" if current else word
        if current and text_width(trial, size, bold) > max_width:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    return lines or [""]


def fit_lines(
    text: str, max_width: float, *, start: int, minimum: int, max_lines: int, bold: bool = False
) -> tuple[int, list[str]]:
    """The largest size from start down to minimum at which the text wraps into max_lines; at the
    minimum the last line ends with an ellipsis."""
    size = start
    while True:
        lines = wrap(text, size, max_width, bold)
        if len(lines) <= max_lines:
            return size, lines
        if size <= minimum:
            kept = lines[:max_lines]
            rest = " ".join(lines[max_lines - 1 :])
            kept[-1] = ellipsize(rest, size, max_width, bold)
            return size, kept
        size -= 2


# -- the builder --------------------------------------------------------------------------------


class Builder:
    """Collects the items of one image; every method returns what it placed so callers can stack."""

    def __init__(self, width: int, height: int, background: Color = theme.BACKGROUND) -> None:
        self.spec = Spec(width, height, background)

    def text(
        self,
        x: float,
        y: float,
        text: str,
        size: int,
        color: Color = theme.INK,
        *,
        bold: bool = False,
        align: Align = "left",
        role: str = "",
    ) -> Box:
        """Place one line. x is the left edge, the centre or the right edge, by align; y the top."""
        text = clean_text(text)
        w = text_width(text, size, bold)
        x0 = x if align == "left" else x - w / 2 if align == "center" else x - w
        box = Box(x0, y, x0 + w, y + line_height(size))
        self.spec.items.append(Text(text, box, size, color, bold, role))
        return box

    def block(
        self,
        x: float,
        y: float,
        lines: list[str],
        size: int,
        color: Color = theme.INK,
        *,
        bold: bool = False,
        role: str = "",
    ) -> float:
        """Stack lines from y; returns the y below the last line."""
        for line in lines:
            self.text(x, y, line, size, color, bold=bold, role=role)
            y += line_height(size)
        return y

    def rect(
        self,
        box: Box,
        fill: Color | None = None,
        *,
        outline: Color | None = None,
        outline_width: int = 0,
        radius: int = 0,
        role: str = "",
    ) -> None:
        self.spec.items.append(Rect(box, fill, outline, outline_width, radius, role))

    def circle(
        self,
        cx: float,
        cy: float,
        r: float,
        fill: Color | None = None,
        *,
        outline: Color | None = None,
        outline_width: int = 0,
        role: str = "",
    ) -> None:
        box = Box(cx - r, cy - r, cx + r, cy + r)
        self.spec.items.append(Ellipse(box, fill, outline, outline_width, role))

    def line(self, points: list[Point], color: Color, width: int = 2, role: str = "") -> None:
        self.spec.items.append(Line(tuple(points), color, width, role))

    def dashed(
        self, a: Point, b: Point, color: Color, width: int = 2, dash: float = 14, role: str = ""
    ) -> None:
        """A dashed straight line, drawn as separate short segments."""
        length = math.hypot(b[0] - a[0], b[1] - a[1])
        if length == 0:
            return
        ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
        pos = 0.0
        while pos < length:
            end = min(pos + dash, length)
            seg = [(a[0] + ux * pos, a[1] + uy * pos), (a[0] + ux * end, a[1] + uy * end)]
            self.line(seg, color, width, role)
            pos += dash * 1.8

    def polygon(self, points: list[Point], fill: Color, role: str = "") -> None:
        self.spec.items.append(Polygon(tuple(points), fill, role))

    def image(self, box: Box, ref: ImageRef, radius: int = 0, role: str = "") -> None:
        self.spec.items.append(ImageSlot(box, ref, radius, role))

    def icon(self, kind: str, cx: float, cy: float, r: float, color: Color) -> None:
        """A small pictogram made of shapes, centred on (cx, cy) within radius r."""
        w = max(2, round(r / 4))
        if kind == "check":
            tick = [
                (cx - 0.55 * r, cy),
                (cx - 0.15 * r, cy + 0.45 * r),
                (cx + 0.6 * r, cy - 0.45 * r),
            ]
            self.line(tick, color, w)
        elif kind == "cross":
            self.line([(cx - 0.5 * r, cy - 0.5 * r), (cx + 0.5 * r, cy + 0.5 * r)], color, w)
            self.line([(cx - 0.5 * r, cy + 0.5 * r), (cx + 0.5 * r, cy - 0.5 * r)], color, w)
        elif kind == "warn":
            tri = [(cx, cy - 0.85 * r), (cx + 0.9 * r, cy + 0.7 * r), (cx - 0.9 * r, cy + 0.7 * r)]
            self.polygon(tri, color)
            self.line([(cx, cy - 0.3 * r), (cx, cy + 0.25 * r)], theme.WHITE, w)
            self.circle(cx, cy + 0.5 * r, max(1.5, w / 2), theme.WHITE)
        elif kind == "down":
            tri = [(cx - 0.7 * r, cy - 0.5 * r), (cx + 0.7 * r, cy - 0.5 * r), (cx, cy + 0.7 * r)]
            self.polygon(tri, color)
        elif kind == "half":
            self.circle(cx, cy, 0.8 * r, None, outline=color, outline_width=w)
            arc = [
                (cx - 0.8 * r * math.sin(math.radians(a)), cy - 0.8 * r * math.cos(math.radians(a)))
                for a in range(0, 181, 15)
            ]
            self.polygon(arc, color)
        elif kind == "sun":
            self.circle(cx, cy, 0.38 * r, color)
            for k in range(8):
                a = math.radians(45 * k)
                ray = [
                    (cx + 0.58 * r * math.cos(a), cy + 0.58 * r * math.sin(a)),
                    (cx + 0.9 * r * math.cos(a), cy + 0.9 * r * math.sin(a)),
                ]
                self.line(ray, color, w)
        elif kind == "unknown":
            self.circle(cx, cy, 0.7 * r, None, outline=color, outline_width=w)
        else:
            raise ValueError(f"unknown icon {kind!r}")

    def badge(
        self,
        x: float,
        y: float,
        label: str,
        size: int,
        fill: Color,
        icon: str | None = None,
        *,
        role: str = "",
        pad: int = 14,
    ) -> Box:
        """A rounded chip with an optional icon and a word; (x, y) is its top-left corner."""
        h = line_height(size) + 12
        icon_w = h * 0.9 if icon else 0
        w = pad * 2 + icon_w + text_width(label, size, True)
        box = Box(x, y, x + w, y + h)
        self.rect(box, fill, radius=int(h / 2), role=f"{role}_chip" if role else "")
        ink = theme.on_color(fill)
        if icon:
            self.icon(icon, x + pad + icon_w / 2 - 2, y + h / 2, h * 0.3, ink)
        self.text(x + pad + icon_w, y + 6, label, size, ink, bold=True, role=role)
        return box
