"""GET /api/dashboard (web-api.md section 10.11)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.engine import UpcomingDay
from plantnurse.domain.enums import AttentionReason, TaskKind, UnavailableReason
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.light_weather import Weather, WeatherSummary
from plantnurse.domain.nudges import NudgeStore
from plantnurse.web.deps import local_today, provide
from plantnurse.web.models import PlantRef
from plantnurse.web.screen_models import AlertOut, Composer, OccurrenceItem, composer

router = APIRouter()


class UpcomingPlantOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant: PlantRef
    next_kind: TaskKind | None
    next_on: date | None
    is_estimate: bool


class UpcomingOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    next_care_day: date | None
    next_care_day_plant_count: int
    per_plant: tuple[UpcomingPlantOut, ...]  # by next_on (null last), then nickname, then plant_id
    days: tuple[UpcomingDay, ...]


class WeatherLineOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: Literal["ready", "not_available"]
    summary: WeatherSummary | None
    reason: UnavailableReason | None


class AttentionOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant: PlantRef
    rank: int  # 1 = most severe
    reasons: tuple[AttentionReason, ...]


class DashboardOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    today: date
    due: tuple[OccurrenceItem, ...]
    upcoming: UpcomingOut
    weather: WeatherLineOut
    attention: tuple[AttentionOut, ...]  # the engine's order
    alerts: tuple[AlertOut, ...]  # open urgent alerts, newest first


async def weather_line(weather: Weather, today: date) -> WeatherLineOut:
    try:
        return WeatherLineOut(state="ready", summary=await weather.summary(today), reason=None)
    except NotAvailable as unavailable:
        return WeatherLineOut(state="not_available", summary=None, reason=unavailable.reason)


async def upcoming_out(c: Composer) -> UpcomingOut:
    upcoming = await c.engine.upcoming(c.today, 14)
    rows = [(p, await c.plant_ref(p.plant_id)) for p in upcoming.plants]
    rows.sort(
        key=lambda r: (
            r[0].next_on is None,
            r[0].next_on or date.min,
            r[1].nickname.casefold(),
            r[0].plant_id,
        )
    )
    return UpcomingOut(
        next_care_day=upcoming.next_care_day,
        next_care_day_plant_count=upcoming.next_care_day_plant_count,
        per_plant=tuple(
            UpcomingPlantOut(
                plant=ref, next_kind=p.next_kind, next_on=p.next_on, is_estimate=p.is_estimate
            )
            for p, ref in rows
        ),
        days=upcoming.days,
    )


@router.get("/api/dashboard")
async def dashboard(
    c: Annotated[Composer, Depends(composer)],
    today: Annotated[date, Depends(local_today)],
    weather: Annotated[Weather, Depends(provide(Weather))],
    nudges: Annotated[NudgeStore, Depends(provide(NudgeStore))],
) -> DashboardOut:
    return DashboardOut(
        today=today,
        due=await c.items([o for o in await c.tasks.due_on(today) if o.on_today_list(today)]),
        upcoming=await upcoming_out(c),
        weather=await weather_line(weather, today),
        attention=tuple(
            [
                AttentionOut(plant=await c.plant_ref(a.plant_id), rank=a.rank, reasons=a.reasons)
                for a in await c.engine.attention()
            ]
        ),
        alerts=await c.alerts(await nudges.open_alerts(today)),
    )
