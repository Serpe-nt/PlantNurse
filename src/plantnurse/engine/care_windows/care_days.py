"""The care-day rule (care-rules.md section 7.1), one pure function for planning and for Upcoming."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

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
    2  # a healthy plant's open item makes a care day on its latest day and this many days after
)
BACKOFF_EVERY = 3  # then on every third day (care-rules.md 7.1, owner decision 2026-12-13, Q16)


def reached_latest(item: Occurrence, day: date) -> bool:
    """The item is at its latest day or overdue; a snoozed item counts from its snoozed_until."""
    return day >= item.latest_on and (item.snoozed_until is None or day >= item.snoozed_until)


def effective_latest(item: Occurrence) -> date:
    return max(item.latest_on, item.snoozed_until or item.latest_on)


def rides_along(item: Occurrence) -> bool:
    """A risk photo or a risk fix: it joins a care message that goes out, never makes a care day (Q17)."""
    return item.kind is TaskKind.risk_fix or (
        item.kind is TaskKind.photo_request
        and (item.source_ref or "").startswith(RISK_PHOTO_PREFIX)
    )


def makes_care_day(item: Occurrence, day: date, healthy_plants: frozenset[PlantId] | None) -> bool:
    """The item has reached its latest day and counts today. A healthy plant's item backs off:
    its latest day, the two days after, then every third day. `healthy_plants` None means no back-off."""
    if rides_along(item) or not reached_latest(item, day):
        return False
    if healthy_plants is None or item.plant_id not in healthy_plants:
        return True
    gap = (day - effective_latest(item)).days
    return gap <= BACKOFF_DAYS or (gap - BACKOFF_DAYS) % BACKOFF_EVERY == 0


def is_care_day(
    items: Sequence[Occurrence],
    preferred_days: Sequence[int],
    day: date,
    drought_waterings: frozenset[OccurrenceId] = frozenset(),
    healthy_plants: frozenset[PlantId] | None = None,
) -> bool:
    preferred = day.isoweekday() in preferred_days
    for item in items:
        if item.state not in OPEN_STATES:
            continue
        if makes_care_day(item, day, healthy_plants):
            return True
        if (
            preferred
            and item.kind in PREFERRED_KINDS
            and item.includes(day)
            and not (item.id in drought_waterings and day < item.due_on)
        ):
            return True
    return False


def care_days(
    items: Sequence[Occurrence],
    preferred_days: Sequence[int],
    from_date: date,
    days: int,
    *,
    drought_waterings: frozenset[OccurrenceId] = frozenset(),
    healthy_plants: frozenset[PlantId] | None = None,
) -> tuple[date, ...]:
    """The care days in from_date .. from_date + days - 1.

    A day is a care day when an open item has reached its latest day or is overdue, or when it is a
    preferred weekday (ISO 1-7) and a watering, check or reservoir item is inside its window. A chore
    alone never makes a care day before its latest day. `drought_waterings` names the drought-tolerant
    waterings, which a preferred day never pulls before their due day. Risk photos and risk fixes never
    make a care day. Items of `healthy_plants` back off once overdue (latest day, +1, +2, then every
    third day); None leaves every item daily once overdue.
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
        )
    )
