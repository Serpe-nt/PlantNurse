"""QA9 Q31: label ink on coloured fills is chosen by WCAG contrast, and drawing changes bump versions."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import LightBand, PlantStatus, RenderKind
from plantnurse.render import theme
from plantnurse.render.constants import RENDERER_VERSIONS
from plantnurse.render.layout import Builder, Rect, Text

FILLS = [
    *theme.STATUS_COLOR.values(),
    *theme.VERDICT_COLOR.values(),
    theme.UNKNOWN,
    theme.SCORCH_COLOR,
    theme.ACCENT,
    theme.SUN,
]


@pytest.mark.parametrize("fill", FILLS)
def test_on_color_is_the_higher_contrast_ink(fill: theme.Color) -> None:
    ink = theme.on_color(fill)
    other = theme.WHITE if ink == theme.BLACK else theme.BLACK
    assert theme.contrast_ratio(ink, fill) >= theme.contrast_ratio(other, fill)
    assert theme.contrast_ratio(ink, fill) >= 4.5


def test_stressed_chip_label_is_legible() -> None:
    b = Builder(400, 100)
    b.badge(
        0,
        0,
        "Stressed",
        theme.SIZE_SMALL,
        theme.STATUS_COLOR[PlantStatus.stressed],
        theme.STATUS_ICON[PlantStatus.stressed],
        role="status",
    )
    chip = next(i for i in b.spec.items if isinstance(i, Rect) and i.role == "status_chip")
    label = next(i for i in b.spec.items if isinstance(i, Text) and i.role == "status")
    assert chip.fill is not None
    assert theme.contrast_ratio(tuple(label.color[:3]), tuple(chip.fill[:3])) >= 4.5  # type: ignore[arg-type]


def test_very_bright_marker_number_is_legible() -> None:
    fill = theme.VERDICT_COLOR[LightBand.very_bright]
    assert theme.contrast_ratio(theme.on_color(fill), fill) >= 4.5


def test_unknown_chip_ink_is_legible() -> None:
    assert theme.contrast_ratio(theme.on_color(theme.UNKNOWN), theme.UNKNOWN) >= 4.5


def test_renderer_versions_bumped_for_ink_change() -> None:
    assert RENDERER_VERSIONS[RenderKind.plant_card] != "card-1"
    assert RENDERER_VERSIONS[RenderKind.room_map] != "map-4"
    assert RENDERER_VERSIONS[RenderKind.health_timeline] != "timeline-1"
