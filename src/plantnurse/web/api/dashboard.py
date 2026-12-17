"""GET /api/dashboard (web-api.md section 10.11)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.engine import Upcoming, UpcomingDay
from plantnurse.domain.enums import AttentionReason, TaskKind, UnavailableReason
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.light_weather import Weather, WeatherSummary
from plantnurse.domain.nudges import Nudge, NudgeStore
from plantnurse.domain.services import Occurrence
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


def next_care_after(
    upcoming: Upcoming, today: date, due: Collection[Occurrence]
) -> tuple[date | None, int]:
    """The first care day after today holding a plant that is not already due, and the count of those
    plants only; never today (an early item on a care day is on that day's message: care-rules 7)."""
    due_plants = {o.plant_id for o in due}
    for d in upcoming.days:
        fresh = [p for p in d.plant_ids if p not in due_plants]
        if d.is_care_day and d.day > today and fresh:
            return d.day, len(fresh)
    return None, 0


async def upcoming_out(c: Composer, due: Collection[Occurrence]) -> UpcomingOut:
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
    next_day, next_count = next_care_after(upcoming, c.today, due)
    return UpcomingOut(
        next_care_day=next_day,
        next_care_day_plant_count=next_count,
        per_plant=tuple(
            UpcomingPlantOut(
                plant=ref, next_kind=p.next_kind, next_on=p.next_on, is_estimate=p.is_estimate
            )
            for p, ref in rows
        ),
        days=upcoming.days,
    )


async def _of_active_plants(c: Composer, nudges: Sequence[Nudge]) -> list[Nudge]:
    """An archived plant's care has ended (services.md Inventory 7), so its open alert is not shown."""
    return [
        n for n in nudges if n.plant_id is None or (await c.plant(n.plant_id)).archived_at is None
    ]


@router.get("/api/dashboard")
async def dashboard(
    c: Annotated[Composer, Depends(composer)],
    today: Annotated[date, Depends(local_today)],
    weather: Annotated[Weather, Depends(provide(Weather))],
    nudges: Annotated[NudgeStore, Depends(provide(NudgeStore))],
) -> DashboardOut:
    due = [o for o in await c.tasks.due_on(today) if o.on_today_list(today)]
    return DashboardOut(
        today=today,
        due=await c.items(due),
        upcoming=await upcoming_out(c, due),
        weather=await weather_line(weather, today),
        attention=tuple(
            [
                AttentionOut(plant=await c.plant_ref(a.plant_id), rank=a.rank, reasons=a.reasons)
                for a in await c.engine.attention()
            ]
        ),
        alerts=await c.alerts(await _of_active_plants(c, await nudges.open_alerts(today))),
    )
