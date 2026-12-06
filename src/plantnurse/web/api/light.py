"""GET /api/plants/{plant_id}/light/monthly (web-api.md section 10.13)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.enums import HeightSource, LightClass, UnavailableReason
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import Light
from plantnurse.web.api.plant_detail import estimated_profile, profile_of
from plantnurse.web.deps import provide
from plantnurse.web.models import BoundedId
from plantnurse.web.screen_models import Composer, Thresholds, composer

router = APIRouter()


class MonthLightOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    month: int  # 1..12
    dli_level: float  # level plane at canopy height
    dli_tilted: float  # extra information
    sun_hours: float  # the beam reaches the plant and DNI is at least 120 W/m2


class MonthlyLightOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["ready", "not_available"]
    reason: UnavailableReason | None
    current_month: int  # household-local
    months: tuple[MonthLightOut, ...]  # 12, January first; empty when not available
    light_class: LightClass | None
    thresholds: Thresholds | None  # null when the species is unknown
    thresholds_are_estimate: bool
    height_is_estimate: bool


@router.get("/api/plants/{plant_id}/light/monthly")
async def monthly_light(
    plant_id: BoundedId,
    c: Annotated[Composer, Depends(composer)],
    species: Annotated[SpeciesKnowledge, Depends(provide(SpeciesKnowledge))],
    light: Annotated[Light, Depends(provide(Light))],
) -> MonthlyLightOut:
    pid = PlantId(plant_id)
    plant = await c.plant(pid)
    profile = await profile_of(species, plant.species_key)
    thresholds = None
    if profile is not None:
        limits = light.thresholds(profile.light_class)
        thresholds = Thresholds(survival=limits.survival_min, good_growth=limits.good_growth_min)
    light_class = profile.light_class if profile else None
    estimate = estimated_profile(profile)
    try:
        monthly = await light.monthly_profile(pid)
    except NotAvailable as unavailable:
        return MonthlyLightOut(
            state="not_available",
            reason=unavailable.reason,
            current_month=c.today.month,
            months=(),
            light_class=light_class,
            thresholds=thresholds,
            thresholds_are_estimate=estimate,
            height_is_estimate=False,
        )
    return MonthlyLightOut(
        state="ready",
        reason=None,
        months=tuple(
            MonthLightOut(
                month=m.month, dli_level=m.dli_level, dli_tilted=m.dli_tilted, sun_hours=m.sun_hours
            )
            for m in monthly.months
        ),
        current_month=c.today.month,
        light_class=light_class,
        thresholds=thresholds,
        thresholds_are_estimate=estimate,
        height_is_estimate=monthly.height_source is HeightSource.default,
    )
