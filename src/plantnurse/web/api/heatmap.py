"""GET /api/rooms/{room_id}/heatmap (web-api.md section 10.14).

Reads the cached result through the Light protocol only; it never computes light. With nothing
cached it asks Light to queue the room's job and answers 202 at once."""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.enums import HeatmapSpotKind, LightClass, UnavailableReason
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import PlantId, RoomId, WindowId
from plantnurse.domain.light_weather import (
    HeatmapComputing,
    HeatmapReady,
    HeatmapResult,
    HeatmapSpot,
    Light,
)
from plantnurse.web.api.plant_detail import profile_of
from plantnurse.web.deps import provide
from plantnurse.web.models import BoundedId
from plantnurse.web.screen_models import Composer, composer

router = APIRouter()

# What a legend bin names: the brightest class whose good-growth minimum the bin reaches.
CLASS_PHRASES = {
    LightClass.low_light: "low-light plants",
    LightClass.medium: "medium-light plants",
    LightClass.bright_indirect: "bright indirect light",
    LightClass.some_direct_sun: "some direct sun",
    LightClass.full_sun: "full sun",
}
EN_DASH = chr(0x2013)  # the range separator of the legend labels
# A result the job has not produced yet: Light.heatmap says so with these reasons.
PREPARING_REASONS = (UnavailableReason.not_computed, UnavailableReason.computing)


class LegendBin(BaseModel):
    model_config = ConfigDict(frozen=True)

    index: int
    min_dli: float
    max_dli: float | None  # null for the top bin
    label: str
    reaches: LightClass | None  # brightest class whose good-growth minimum <= min_dli


class HeatmapSpotOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    spot_id: str  # the spot's index in HeatmapResult.spots, as text; stable within one result
    kind: HeatmapSpotKind
    x_m: float
    y_m: float
    height_m: float
    window_id: WindowId | None
    plant_id: PlantId | None
    dli_level: tuple[float, ...]  # 12 values, January first
    sun_hours: tuple[float, ...]
    bins: tuple[int, ...]  # 12 legend indices
    suitable: bool | None  # set only when a plant is selected and its class is known


class SpotPosition(BaseModel):
    model_config = ConfigDict(frozen=True)

    x_m: float
    y_m: float
    height_m: float


class HeatmapOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["ready"]
    stale: bool  # a newer result is being computed
    room_id: RoomId
    computed_at: datetime
    heights_m: tuple[float, ...]
    spots: tuple[HeatmapSpotOut, ...]
    legend: tuple[LegendBin, ...]
    selected_plant_id: PlantId | None
    selection: Literal["none", "ready", "species_unknown"]
    selected_plant_position: SpotPosition | None


class HeatmapPendingOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["preparing", "not_available"]
    reason: UnavailableReason | None  # set for not_available


def legend_of(light: Light) -> tuple[LegendBin, ...]:
    """Six bins from 0; the five classes' good-growth minimums, sorted, are the edges."""
    classes = sorted(LightClass, key=lambda c: light.thresholds(c).good_growth_min)
    edges = [light.thresholds(c).good_growth_min for c in classes]
    bins = [
        LegendBin(
            index=0,
            min_dli=0.0,
            max_dli=edges[0],
            label=f"Under {edges[0]:g} mol/m²/day · too dark for most plants",
            reaches=None,
        )
    ]
    for i, light_class in enumerate(classes, start=1):
        top = i == len(classes)
        upper = None if top else edges[i]
        label = (
            f"{edges[i - 1]:g}+ · {CLASS_PHRASES[light_class]}"
            if upper is None
            else f"{edges[i - 1]:g}{EN_DASH}{upper:g} · {CLASS_PHRASES[light_class]}"
        )
        bins.append(
            LegendBin(
                index=i, min_dli=edges[i - 1], max_dli=upper, label=label, reaches=light_class
            )
        )
    return tuple(bins)


def spot_key(spot: HeatmapSpot) -> tuple[HeatmapSpotKind, float, float, float, PlantId | None]:
    return (spot.kind, spot.x_m, spot.y_m, spot.height_m, spot.plant_id)


def heatmap_out(
    result: HeatmapResult,
    *,
    stale: bool,
    legend: tuple[LegendBin, ...],
    suits: dict[tuple[HeatmapSpotKind, float, float, float, PlantId | None], bool] | None,
    plant_id: PlantId | None,
    selection: Literal["none", "ready", "species_unknown"],
    position: SpotPosition | None,
) -> HeatmapOut:
    edges = [b.min_dli for b in legend[1:]]
    return HeatmapOut(
        state="ready",
        stale=stale,
        room_id=result.room_id,
        computed_at=result.computed_at,
        heights_m=result.heights_m,
        spots=tuple(
            HeatmapSpotOut(
                spot_id=str(index),
                kind=spot.kind,
                x_m=spot.x_m,
                y_m=spot.y_m,
                height_m=spot.height_m,
                window_id=spot.window_id,
                plant_id=spot.plant_id,
                dli_level=tuple(m.dli_level for m in spot.months),
                sun_hours=tuple(m.sun_hours for m in spot.months),
                bins=tuple(bisect_right(edges, m.dli_level) for m in spot.months),
                suitable=None if suits is None else suits.get(spot_key(spot)),
            )
            for index, spot in enumerate(result.spots)
        ),
        legend=legend,
        selected_plant_id=plant_id,
        selection=selection,
        selected_plant_position=position,
    )


@router.get("/api/rooms/{room_id}/heatmap", response_model=HeatmapOut | HeatmapPendingOut)
async def room_heatmap(
    room_id: BoundedId,
    response: Response,
    c: Annotated[Composer, Depends(composer)],
    species: Annotated[SpeciesKnowledge, Depends(provide(SpeciesKnowledge))],
    light: Annotated[Light, Depends(provide(Light))],
    plant_id: BoundedId | None = None,
) -> HeatmapOut | HeatmapPendingOut:
    rid = RoomId(room_id)
    pid = PlantId(plant_id) if plant_id is not None else None
    plant = (
        await c.plant(pid) if pid is not None else None
    )  # an unknown plant is 404 before anything runs
    view = await light.heatmap(rid)
    if isinstance(view, HeatmapReady):
        result, stale = view.result, False
    elif isinstance(view, HeatmapComputing) and view.previous is not None:
        result, stale = view.previous, True
    elif isinstance(view, HeatmapComputing) or view.reason in PREPARING_REASONS:
        await light.request_heatmap(rid)  # idempotent: one job per room
        response.status_code = 202
        return HeatmapPendingOut(state="preparing", reason=None)
    else:
        return HeatmapPendingOut(state="not_available", reason=view.reason)

    selection: Literal["none", "ready", "species_unknown"] = "none"
    suits: dict[tuple[HeatmapSpotKind, float, float, float, PlantId | None], bool] | None = None
    position = None
    if plant is not None:
        profile = await profile_of(species, plant.species_key)
        if profile is None:
            selection = "species_unknown"
        else:
            try:
                rated = await light.suitable_spots(rid, profile.light_class)
                suits = {spot_key(r.spot): r.suits for r in rated.spots}
                selection = "ready"
            except NotAvailable:
                pass  # the result went away between the two reads: show the map without a selection
        p = plant.placement
        if p is not None and p.room_id == rid and p.x_m is not None and p.y_m is not None:
            position = SpotPosition(x_m=p.x_m, y_m=p.y_m, height_m=p.canopy_height_m)
    return heatmap_out(
        result,
        stale=stale,
        legend=legend_of(light),
        suits=suits,
        plant_id=pid,
        selection=selection,
        position=position,
    )
