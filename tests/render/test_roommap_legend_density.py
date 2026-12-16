"""Dense legends keep every plant name and no text boxes touch (render.md rules 5 and 13)."""

from __future__ import annotations

import pytest

from plantnurse.domain.enums import LightBand
from plantnurse.render.roommap import build_room_map
from tests.render import factories as f


@pytest.mark.parametrize("band", [None, LightBand.very_bright, LightBand.good])
@pytest.mark.parametrize("scorch", [True, False])
@pytest.mark.parametrize("placed", [True, False])
@pytest.mark.parametrize("size", [(6.0, 5.0), (3.0, 2.5)])
def test_thirty_plants_keep_their_names_and_do_not_overlap(
    band: LightBand | None, scorch: bool, placed: bool, size: tuple[float, float]
) -> None:
    plants = tuple(
        f.plant(
            i,
            name=f"Fern {i}",
            band=band,
            scorch=scorch,
            x=(0.3 + (i * 0.37) % (size[0] - 0.6)) if placed else None,
            y=(0.3 + (i * 0.53) % (size[1] - 0.6)) if placed else None,
        )
        for i in range(1, 31)
    )
    spec = build_room_map(f.room(width_m=size[0], depth_m=size[1], plants=plants))
    entries = [t.text for t in spec.texts if t.role == "legend_entry"]
    assert len(entries) == 30
    assert {e.split(" · ")[0] for e in entries} == {f"Fern {i}" for i in range(1, 31)}
    assert all(("scorch" in e) == scorch for e in entries)
    assert spec.problems() == []
