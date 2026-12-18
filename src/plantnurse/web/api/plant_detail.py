"""GET /api/plants and GET /api/plants/{plant_id} (web-api.md sections 10.5 and 10.12)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.ai import SpeciesKnowledge, SpeciesProfile
from plantnurse.domain.care_advisor import BestSpotAdvice, CheckWording, StandingRisk
from plantnurse.domain.engine import Decision, DecisionStore
from plantnurse.domain.enums import (
    CareKind,
    Drainage,
    GrowingMedium,
    HeightPreset,
    HeightSource,
    Language,
    LightBand,
    LightClass,
    PotMaterial,
    PotSize,
    ProfileSource,
    RoomKind,
    SpotDistance,
    SpotSide,
    SunTolerance,
    UnavailableReason,
)
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import AttachmentId, PlantId, RoomId, SpeciesKey, WindowId
from plantnurse.domain.light_weather import Light
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import Care, Photos, Plant, Room
from plantnurse.web.constants import RECENT_LIMIT
from plantnurse.web.deps import provide
from plantnurse.web.models import BoundedId, MemberRef, PlantRef
from plantnurse.web.screen_models import (
    AdviceOut,
    AlertOut,
    CareEntryOut,
    Composer,
    OccurrenceItem,
    ReadingOut,
    Thresholds,
    composer,
    ref_of,
)

router = APIRouter()

# The quick-care buttons of plant detail (web-api.md 11.3); the rest of 11.3 are other endpoints.
QUICK_CARE = (CareKind.water, CareKind.feed, CareKind.mist, CareKind.rotate, CareKind.clean_leaves)


class PlantListItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant: PlantRef
    species_name: str | None
    room_id: RoomId | None
    room_name: str | None
    outdoor: bool


class PlantsOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plants: tuple[PlantListItem, ...]  # non-archived, by nickname (casefold), then plant_id


class PlantFactsOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant: PlantRef
    species_key: SpeciesKey | None
    species_name: str | None
    species_confidence: float | None
    species_confirmed: bool
    medium: GrowingMedium
    pot_size: PotSize
    pot_diameter_cm: float | None
    pot_height_cm: float | None
    pot_material: PotMaterial
    drainage: Drainage
    saucer: bool | None
    plant_height_cm: float | None
    near_radiator: bool
    outdoor: bool
    rain_exposed: bool
    new_to_home_on: date | None
    added_by: MemberRef
    added_at: datetime
    archived: bool
    revision: int
    care_state_revision: int
    latest_photo_id: AttachmentId | None


class PlacementOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    room_id: RoomId
    room_name: str
    room_kind: RoomKind
    x_m: float | None
    y_m: float | None
    canopy_height_m: float
    height_preset: HeightPreset
    height_source: HeightSource
    height_is_estimate: bool  # height_source == default
    canopy_width_m: float | None
    window_id: WindowId | None
    spot_distance: SpotDistance | None
    spot_side: SpotSide | None
    effective_from: datetime


class LightVerdictOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["ready", "species_unknown", "not_available"]
    reason: UnavailableReason | None
    band: LightBand | None
    scorch: bool | None  # a separate flag, never a band
    basis_dli: float | None  # the mean of the six brightest months
    light_class: LightClass | None
    sun_tolerance: SunTolerance | None
    thresholds: Thresholds | None
    thresholds_are_estimate: bool  # the species profile is unreviewed or generic
    height_is_estimate: bool  # the canopy height is a default


class DecisionOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    decision: Decision
    is_current: bool  # false when it was made for an earlier date


class PlantDetailOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    facts: PlantFactsOut
    placement: PlacementOut | None
    light: LightVerdictOut
    standing_risks: tuple[StandingRisk, ...]
    best_spot: BestSpotAdvice
    advice: AdviceOut | None  # null for an archived plant: the engine advises active plants only
    items: tuple[OccurrenceItem, ...]
    recent_care: tuple[CareEntryOut, ...]
    recent_readings: tuple[ReadingOut, ...]
    decision: DecisionOut | None
    check: CheckWording | None  # null for water culture
    quick_care: tuple[CareKind, ...]
    alerts: tuple[AlertOut, ...]


def estimated_profile(profile: SpeciesProfile | None) -> bool:
    """Thresholds from an unreviewed or generic species profile are estimates."""
    return profile is not None and (not profile.reviewed or profile.source is ProfileSource.generic)


async def profile_of(species: SpeciesKnowledge, key: SpeciesKey | None) -> SpeciesProfile | None:
    return await species.get(key) if key is not None else None


async def light_verdict(
    light: Light, plant_id: PlantId, profile: SpeciesProfile | None
) -> LightVerdictOut:
    if profile is None:
        return LightVerdictOut(
            state="species_unknown",
            reason=None,
            band=None,
            scorch=None,
            basis_dli=None,
            light_class=None,
            sun_tolerance=None,
            thresholds=None,
            thresholds_are_estimate=False,
            height_is_estimate=False,
        )
    try:
        verdict = await light.light_verdict(plant_id, profile.light_class, profile.sun_tolerance)
    except NotAvailable as unavailable:
        return LightVerdictOut(
            state="not_available",
            reason=unavailable.reason,
            band=None,
            scorch=None,
            basis_dli=None,
            light_class=None,
            sun_tolerance=None,
            thresholds=None,
            thresholds_are_estimate=estimated_profile(profile),
            height_is_estimate=False,
        )
    return LightVerdictOut(
        state="ready",
        reason=None,
        band=verdict.band,
        scorch=verdict.scorch_risk,
        basis_dli=verdict.growing_season_dli,
        light_class=verdict.light_class,
        sun_tolerance=verdict.sun_tolerance,
        thresholds=Thresholds(
            survival=verdict.thresholds.survival_min, good_growth=verdict.thresholds.good_growth_min
        ),
        thresholds_are_estimate=estimated_profile(profile),
        height_is_estimate=verdict.height_source is HeightSource.default,
    )


def placement_out(plant: Plant, room: Room) -> PlacementOut | None:
    p = plant.placement
    if p is None:
        return None
    return PlacementOut(
        room_id=room.id,
        room_name=room.name,
        room_kind=room.kind,
        x_m=p.x_m,
        y_m=p.y_m,
        canopy_height_m=p.canopy_height_m,
        height_preset=p.height_preset,
        height_source=p.height_source,
        height_is_estimate=p.height_source is HeightSource.default,
        canopy_width_m=p.canopy_width_m,
        window_id=p.window_id,
        spot_distance=p.spot_distance,
        spot_side=p.spot_side,
        effective_from=p.effective_from,
    )


async def shown_decision(c: Composer, d: Decision) -> Decision:
    """The decision's stored English texts in the reader's language (i18n.md 5 rule 6), one batch."""
    if c.lang is Language.en:
        return d
    slots = [
        d.reason,
        d.technique_hint,
        d.question,
        *(t.note for t in d.extra_tasks),
        *(o.reason for o in d.guard_overrides),
    ]
    shown = iter(await c.show([s for s in slots if s]))

    def next_text(s: str | None) -> str | None:
        return next(shown) if s else s

    # Evaluation order is the slot order above.
    reason, hint, question = next_text(d.reason), next_text(d.technique_hint), next_text(d.question)
    notes = [next_text(t.note) for t in d.extra_tasks]
    why = [next_text(o.reason) for o in d.guard_overrides]
    return d.model_copy(
        update={
            "reason": reason,
            "technique_hint": hint,
            "question": question,
            "extra_tasks": tuple(
                t.model_copy(update={"note": n}) for t, n in zip(d.extra_tasks, notes, strict=True)
            ),
            "guard_overrides": tuple(
                o.model_copy(update={"reason": r})
                for o, r in zip(d.guard_overrides, why, strict=True)
            ),
        }
    )


@router.get("/api/plants")
async def list_plants(c: Annotated[Composer, Depends(composer)]) -> PlantsOut:
    rooms = await c.rooms()
    plants = sorted(await c.inventory.plants(), key=lambda p: (p.nickname.casefold(), p.id))
    return PlantsOut(
        plants=tuple(
            PlantListItem(
                plant=ref_of(p),
                species_name=p.species_name,
                room_id=p.placement.room_id if p.placement else None,
                room_name=rooms[p.placement.room_id].name if p.placement else None,
                outdoor=p.outdoor,
            )
            for p in plants
        )
    )


@router.get("/api/plants/{plant_id}")
async def plant_detail(
    plant_id: BoundedId,
    c: Annotated[Composer, Depends(composer)],
    photos: Annotated[Photos, Depends(provide(Photos))],
    species: Annotated[SpeciesKnowledge, Depends(provide(SpeciesKnowledge))],
    light: Annotated[Light, Depends(provide(Light))],
    decisions: Annotated[DecisionStore, Depends(provide(DecisionStore))],
    nudges: Annotated[NudgeStore, Depends(provide(NudgeStore))],
    care: Annotated[Care, Depends(provide(Care))],
) -> PlantDetailOut:
    pid = PlantId(plant_id)
    plant = await c.plant(pid)
    active = plant.archived_at is None
    rooms = await c.rooms()
    latest = await photos.attachments(pid, limit=1)
    current = await decisions.current(pid, c.today)
    if current is None:
        history = await decisions.history(pid, limit=1)
        shown = (
            DecisionOut(decision=await shown_decision(c, history[0]), is_current=False)
            if history
            else None
        )
    else:
        shown = DecisionOut(decision=await shown_decision(c, current), is_current=True)
    return PlantDetailOut(
        facts=PlantFactsOut(
            plant=ref_of(plant),
            species_key=plant.species_key,
            species_name=plant.species_name,
            species_confidence=plant.species_confidence,
            species_confirmed=plant.species_confirmed,
            medium=plant.medium,
            pot_size=plant.pot_size,
            pot_diameter_cm=plant.pot_diameter_cm,
            pot_height_cm=plant.pot_height_cm,
            pot_material=plant.pot_material,
            drainage=plant.drainage,
            saucer=plant.saucer,
            plant_height_cm=plant.plant_height_cm,
            near_radiator=plant.near_radiator,
            outdoor=plant.outdoor,
            rain_exposed=plant.rain_exposed,
            new_to_home_on=plant.new_to_home_on,
            added_by=await c.member(plant.added_by),
            added_at=plant.added_at,
            archived=not active,
            revision=plant.revision,
            care_state_revision=plant.care_state_revision,
            latest_photo_id=latest[0].id if latest else None,
        ),
        placement=placement_out(plant, rooms[plant.placement.room_id]) if plant.placement else None,
        light=await light_verdict(light, pid, await profile_of(species, plant.species_key)),
        standing_risks=await c.advisor.standing_risks(pid, lang=c.lang),
        best_spot=await c.advisor.best_spot(pid, lang=c.lang),
        advice=await c.guarded(pid) if active else None,
        items=await c.items(await c.tasks.open_for_plant(pid)),
        recent_care=tuple(
            [await c.care_entry(e) for e in await care.entries(pid, limit=RECENT_LIMIT)]
        ),
        recent_readings=tuple(
            [await c.reading(r) for r in await care.readings(pid, limit=RECENT_LIMIT)]
        ),
        decision=shown,
        check=await c.wording(pid),
        quick_care=QUICK_CARE,
        alerts=await c.alerts(await nudges.open_alerts(c.today, pid)) if active else (),
    )
