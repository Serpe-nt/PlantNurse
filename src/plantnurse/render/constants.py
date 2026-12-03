"""Constants of the render package: one place, one line of purpose each (render.md)."""

from __future__ import annotations

from datetime import time
from importlib.metadata import version
from pathlib import Path
from types import MappingProxyType
from typing import Final

from PIL import features

from plantnurse.domain.enums import RenderKind

THEME_VERSION: Final[str] = "theme-1"  # bump when palette, type scale, words or fonts change
RENDERER_VERSIONS = MappingProxyType(  # bump a kind when its layout or drawing code changes
    {
        RenderKind.plant_card: "card-1",
        RenderKind.room_map: "map-2",
        RenderKind.sun_chart: "chart-1",
        RenderKind.health_timeline: "timeline-1",
    }
)
# Pillow draws every image (matplotlib is not used); Pillow and the FreeType and raqm it uses can change a pixel.
LIBRARY_VERSIONS = MappingProxyType(
    {
        "pillow": version("pillow"),
        "freetype2": features.version("freetype2") or "none",
        "raqm": features.version("raqm") or "none",
    }
)

FONT_DIR: Final[Path] = Path(__file__).parent / "fonts"  # bundled DejaVu Sans, loaded by path only
FONT_REGULAR: Final[Path] = FONT_DIR / "DejaVuSans.ttf"
FONT_BOLD: Final[Path] = FONT_DIR / "DejaVuSans-Bold.ttf"

SUPERSAMPLE: Final[int] = 2  # draw at 2x and shrink: smooth edges, same bytes every time
PNG_COMPRESS_LEVEL: Final[int] = 6  # fixed zlib level for byte-identical files
LINE_HEIGHT: Final[float] = 1.2  # text box height as a multiple of the font size

RENDER_CONCURRENCY: Final[int] = 1  # drawings at once, in worker threads (starting value)
RENDER_CACHE_MAX_AGE_DAYS: Final[int] = 30  # unused cache entries older than this are pruned
PRUNE_JOB: Final[str] = "render.prune"
PRUNE_AT: Final[time] = time(3, 45)  # household-local time of the daily prune (starting value)

CARD_PHOTO_LOOKBACK: Final[int] = 20  # newest attachments searched for the card photo
TIMELINE_MAX_PHOTOS: Final[int] = 9  # thumbnails on the health timeline
TIMELINE_FETCH_LIMIT: Final[int] = 200  # attachments read to find the newest ones in the window
TIMELINE_DAYS_MIN: Final[int] = 1  # shortest timeline window
TIMELINE_DAYS_MAX: Final[int] = 365  # longest timeline window
CARD_RISKS_SHOWN: Final[int] = 3  # standing risks drawn on the card, then "+N more"
PLACEHOLDER_NAME: Final[str] = "plant"  # the built-in placeholder illustration of the theme
RENDER_FILE_MODE: Final[int] = (
    0o600  # cards hold household photo crops: owner only, like the photo and art stores
)
RENDER_DIR_MODE: Final[int] = 0o700  # the render folder and its two-letter sub-folders
