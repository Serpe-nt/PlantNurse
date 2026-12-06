"""Acceptance 14 and 12: sample outputs for the canonical household, and the measured drawing times.

The samples are written only when RENDER_SAMPLES_DIR names a folder (nothing is committed):
    RENDER_SAMPLES_DIR=/some/folder pytest tests/render/test_samples.py
"""

from __future__ import annotations

import asyncio
import os
import shutil
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from plantnurse.domain.enums import (
    CareKind,
    LightBand,
    PlantStatus,
    RoomKind,
    StatusSource,
    UnavailableReason,
    ViewType,
    Wall,
)
from plantnurse.domain.render import LightSummary, RenderResult
from plantnurse.render.card import build_plant_card
from plantnurse.render.chart import build_sun_chart
from plantnurse.render.constants import FONT_DIR
from plantnurse.render.layout import Spec
from plantnurse.render.raster import rasterise
from plantnurse.render.roommap import build_room_map
from plantnurse.render.timeline import build_health_timeline
from tests.render import factories as f
from tests.render.conftest import World


def edge_specs() -> dict[str, Spec]:
    """The edge cases of acceptance 4 as images: worst-case card, 30 plants, no light, empty timeline."""
    plants = tuple(
        f.plant(
            n,
            x=0.5 + (n % 6) * 0.8,
            y=0.6 + (n // 6) * 0.7,
            band=list(LightBand)[n % 4],
            name=f"Plant with a long name {n}",
            scorch=n % 9 == 0,
        )
        for n in range(1, 31)
    )
    return {
        "edge_card_worst": build_plant_card(
            f.card(
                nickname="Wilhelmina of the Seven Windows and Other Plants",
                risks=tuple(f.ALL_RISKS[:5]),
                light=LightSummary(band=LightBand.very_bright, scorch=True),
                status=PlantStatus.critical,
            )
        ),
        "edge_map_30_plants": build_room_map(
            f.room(
                plants=plants,
                windows=(f.window(Wall.B), f.window(Wall.C, 0.5, 1.0, 2)),
                rotation_deg=30.0,
                sun_path=f.sun((80, 3), (120, 20), (180, 25), (240, 20), (280, 3)),
            )
        ),
        "edge_map_outdoor_24_plants": build_room_map(
            f.room(
                kind=RoomKind.outdoor,
                name="Balcony",
                rotation_deg=270.0,
                plants=tuple(
                    f.plant(
                        n,
                        name=f"Outdoor plant with a long name {n}",
                        band=list(LightBand)[n % 4],
                        scorch=n % 5 == 0,
                    )
                    for n in range(1, 25)
                ),
            )
        ),
        "edge_chart_no_location": build_sun_chart(
            f.chart(unavailable=UnavailableReason.no_location, months=(), growing_season_months=())
        ),
        "edge_timeline_empty": build_health_timeline(f.timeline()),
    }


BUDGET_S = 1.5  # acceptance 12: each renderer under 1.5 s at its output size


async def dress(w: World) -> None:
    """Photos, care history, status changes and approved art for the canonical household."""
    ids = w.ids
    for n, key in enumerate(("monstera", "orchid", "fern", "calathea")):
        await w.add_photo(ids[key], seed=n + 1)
    for n, days in enumerate((80, 61, 44, 30, 18, 9, 3)):
        await w.add_photo(ids["monstera"], seed=10 + n, days_ago=days, view=ViewType.close_up)
    for days in (70, 62, 55, 48, 41, 34, 27, 20, 13, 6):
        await w.water(ids["monstera"], days)
    for days in (60, 30):
        await w.water(ids["monstera"], days, CareKind.feed)
    await w.water(ids["monstera"], 20, CareKind.rotate)
    await w.water(ids["fern"], 3)
    for days, status in (
        (50, PlantStatus.stressed),
        (25, PlantStatus.critical),
        (10, PlantStatus.stressed),
        (4, PlantStatus.healthy),
    ):
        original = w.clock.now()
        from datetime import timedelta

        w.clock.set(original - timedelta(days=days))
        try:
            await w.services.health.set_status(
                w.admin, ids["monstera"], status, reason="sample", source=StatusSource.admin
            )
        finally:
            w.clock.set(original)
    await w.art.generate_missing(w.art.arrange.actor("admin"))
    for pending in await w.art.pending():
        if pending.asset.key in ("backdrop:1", "species:monstera deliciosa"):
            await w.art.approve(w.art.arrange.actor("admin"), pending.asset.asset_id)


async def render_all(w: World) -> dict[str, RenderResult]:
    ids = w.ids
    out: dict[str, RenderResult] = {}
    for key in ("monstera", "sansevieria", "orchid", "calathea", "fern", "pothos_reservoir"):
        out[f"card_{key}"] = await w.render.plant_card(ids[key])
    for key in ("living_room", "bedroom", "balcony"):
        out[f"map_{key}"] = await w.render.room_map(ids[key])
    for key in ("monstera", "fern"):
        out[f"chart_{key}"] = await w.render.sun_chart(ids[key])
    out["timeline_monstera"] = await w.render.health_timeline(ids["monstera"], 90)
    out["timeline_fern"] = await w.render.health_timeline(ids["fern"], 30)
    return out


@pytest.mark.timing
async def test_the_canonical_household_renders_within_budget(world: World) -> None:
    await dress(world)
    timings: dict[str, float] = {}
    results: dict[str, RenderResult] = {}
    ids = world.ids
    calls: dict[str, Callable[[], Awaitable[RenderResult]]] = {
        "plant_card": lambda: world.render.plant_card(ids["monstera"]),
        "room_map": lambda: world.render.room_map(ids["living_room"]),
        "sun_chart": lambda: world.render.sun_chart(ids["monstera"]),
        "health_timeline": lambda: world.render.health_timeline(ids["monstera"], 90),
    }
    for name, call in calls.items():
        start = time.perf_counter()
        results[name] = await call()
        timings[name] = time.perf_counter() - start
    print("measured draw times (s):", {k: round(v, 3) for k, v in timings.items()})
    assert all(t < BUDGET_S for t in timings.values()), timings
    assert len(world.draws) == 4


async def test_write_samples(world: World) -> None:
    target = os.environ.get("RENDER_SAMPLES_DIR")
    if not target:
        pytest.skip("set RENDER_SAMPLES_DIR to write the sample images")
    await dress(world)
    folder = Path(target)
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    for name, result in (await render_all(world)).items():
        shutil.copyfile(result.path, folder / f"{name}.png")
    for name, spec in edge_specs().items():
        await asyncio.to_thread((folder / f"{name}.png").write_bytes, rasterise(spec, {}))
    assert (FONT_DIR / "LICENSE_DEJAVU").exists()
