"""GET /api/household and GET /api/attributions (web-api.md sections 10.2 and 10.3)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.actor import Actor
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import PlantStatus
from plantnurse.domain.light_weather import ATTRIBUTION_COPERNICUS, ATTRIBUTION_OPEN_METEO
from plantnurse.domain.services import Household, Inventory, Tasks
from plantnurse.web.api.dashboard import next_care_after
from plantnurse.web.deps import current_actor, local_today, provide

router = APIRouter()


class StatusCounts(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int
    healthy: int
    stressed: int
    critical: int


class HouseholdOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plants: StatusCounts  # non-archived plants
    rooms: int
    due_today: int  # len(Tasks.due_on(today)) on the Today list
    must_do_today: int  # of those, latest_on <= today
    attention: int  # len(Engine.attention())
    next_care_day: date | None
    next_care_day_plant_count: int
    missing_facts: int  # Inventory.missing_fact_count()
    location_set: bool  # Household.location() is not None
    report_unseen: bool  # CareAdvisor.report_unseen(actor.member_id)


class AttributionsOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    weather: str
    climate: str


@router.get("/api/household")
async def household_summary(
    actor: Annotated[Actor, Depends(current_actor)],
    today: Annotated[date, Depends(local_today)],
    inventory: Annotated[Inventory, Depends(provide(Inventory))],
    tasks: Annotated[Tasks, Depends(provide(Tasks))],
    engine: Annotated[Engine, Depends(provide(Engine))],
    household: Annotated[Household, Depends(provide(Household))],
    advisor: Annotated[CareAdvisor, Depends(provide(CareAdvisor))],
) -> HouseholdOut:
    assert actor.member_id is not None
    plants = await inventory.plants()
    due = [o for o in await tasks.due_on(today) if o.on_today_list(today)]
    next_day, next_count = next_care_after(await engine.upcoming(today, 14), today, due)
    return HouseholdOut(
        plants=StatusCounts(
            total=len(plants),
            healthy=sum(p.status is PlantStatus.healthy for p in plants),
            stressed=sum(p.status is PlantStatus.stressed for p in plants),
            critical=sum(p.status is PlantStatus.critical for p in plants),
        ),
        rooms=len(await inventory.rooms()),
        due_today=len(due),
        must_do_today=sum(o.latest_on <= today for o in due),
        attention=len(await engine.attention()),
        next_care_day=next_day,
        next_care_day_plant_count=next_count,
        missing_facts=await inventory.missing_fact_count(),
        location_set=await household.location() is not None,
        report_unseen=await advisor.report_unseen(actor.member_id),
    )


@router.get("/api/attributions", dependencies=[Depends(current_actor)])
async def attributions() -> AttributionsOut:
    return AttributionsOut(weather=ATTRIBUTION_OPEN_METEO, climate=ATTRIBUTION_COPERNICUS)
