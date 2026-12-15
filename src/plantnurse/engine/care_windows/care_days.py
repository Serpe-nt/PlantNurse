"""The care-day rule (care-rules.md section 7.1), one pure function for planning and for Upcoming."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, timedelta, tzinfo

from plantnurse.domain.enums import TaskKind, TaskState
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import Occurrence

OPEN_STATES = (TaskState.open, TaskState.snoozed)
# A preferred care day counts these only: waterings, checks and reservoir items. A chore never does.
PREFERRED_KINDS = frozenset(
    {
        TaskKind.water,
        TaskKind.refill,
        TaskKind.water_change,
        TaskKind.check,
        TaskKind.reservoir_check,
    }
)
RISK_PHOTO_PREFIX = (
    "risk_photo:"  # source_ref care sets on a healthy plant's standing-risk photo request
)
BACKOFF_DAYS = (
    2  # a healthy plant's open item makes a care day on its start day and this many days after
)
BACKOFF_EVERY = (
    3  # then all stale items together on every third day from the earliest start (7.1, Q16)
)


def reached_latest(item: Occurrence, day: date) -> bool:
    """The item is at its latest day or overdue; a snoozed item counts from its snoozed_until."""
    return day >= item.latest_on and (item.snoozed_until is None or day >= item.snoozed_until)


def effective_latest(item: Occurrence) -> date:
    return max(item.latest_on, item.snoozed_until or item.latest_on)


def cap_intake(items: Iterable[Occurrence], limit: int) -> list[Occurrence]:
    """The items with at most `limit` intake questions: earliest due first, then plant ID (7.4)."""
    items = list(items)
    keep = sorted(
        (o for o in items if o.kind is TaskKind.intake_question),
        key=lambda o: (o.due_on, o.plant_id, o.id),
    )[:limit]
    return [o for o in items if o.kind is not TaskKind.intake_question or o in keep]


def start_day(item: Occurrence, zone: tzinfo | None = None) -> date:
    """The later of the item's effective latest day and its household-local creation day, so an item
    created already overdue is announced from the day it exists (care-rules.md 7.1). No zone: latest day."""
    latest = effective_latest(item)
    return latest if zone is None else max(latest, item.created_at.astimezone(zone).date())


def rides_along(item: Occurrence) -> bool:
    """A risk photo, a risk fix or an intake question: it joins a care message that goes out and never
    makes a care day (Q17, final QA round)."""
    return item.kind in (TaskKind.risk_fix, TaskKind.intake_question, TaskKind.seasonal_advice) or (
        item.kind is TaskKind.photo_request
        and (item.source_ref or "").startswith(RISK_PHOTO_PREFIX)
    )


def is_care_day(
    items: Sequence[Occurrence],
    preferred_days: Sequence[int],
    day: date,
    drought_waterings: frozenset[OccurrenceId] = frozenset(),
    healthy_plants: frozenset[PlantId] | None = None,
    zone: tzinfo | None = None,
) -> bool:
    preferred = day.isoweekday() in preferred_days
    stale: list[date] = []  # start days of the healthy plants' items past their three own days
    for item in items:
        if item.state not in OPEN_STATES:
            continue
        if not rides_along(item) and reached_latest(item, day):
            if healthy_plants is None or item.plant_id not in healthy_plants:
                return True
            start = start_day(item, zone)
            if (day - start).days <= BACKOFF_DAYS:
                return True
            stale.append(start)
        if (
            preferred
            and item.kind in PREFERRED_KINDS
            and item.includes(day)
            and not (item.id in drought_waterings and day < item.due_on)
        ):
            return True
    # one shared phase: every third day counted from the earliest start among the stale items
    return bool(stale) and ((day - min(stale)).days - BACKOFF_DAYS) % BACKOFF_EVERY == 0


def care_days(
    items: Sequence[Occurrence],
    preferred_days: Sequence[int],
    from_date: date,
    days: int,
    *,
    drought_waterings: frozenset[OccurrenceId] = frozenset(),
    healthy_plants: frozenset[PlantId] | None = None,
    zone: tzinfo | None = None,
) -> tuple[date, ...]:
    """The care days in from_date .. from_date + days - 1.

    A day is a care day when an open item has reached its latest day or is overdue, or when it is a
    preferred weekday (ISO 1-7) and a watering, check or reservoir item is inside its window. A chore
    alone never makes a care day before its latest day. `drought_waterings` names the drought-tolerant
    waterings, which a preferred day never pulls before their due day. Risk photos and risk fixes never
    make a care day; nor do intake questions. Items of `healthy_plants` back off: each has its start day (the
    later of its latest day and, given `zone`, its local creation day) and the two days after it, then
    all the stale ones together make a care day every third day from the earliest start (+5, +8, ...);
    None leaves every item daily once overdue.
    """
    return tuple(
        day
        for offset in range(days)
        if is_care_day(
            items,
            preferred_days,
            day := from_date + timedelta(days=offset),
            drought_waterings,
            healthy_plants,
            zone,
        )
    )
