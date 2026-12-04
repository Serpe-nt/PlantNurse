"""The care-day rule (care-rules.md section 7.1), one pure function for planning and for Upcoming."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from plantnurse.domain.enums import TaskKind, TaskState
from plantnurse.domain.ids import OccurrenceId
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


def reached_latest(item: Occurrence, day: date) -> bool:
    """The item is at its latest day or overdue; a snoozed item counts from its snoozed_until."""
    return day >= item.latest_on and (item.snoozed_until is None or day >= item.snoozed_until)


def is_care_day(
    items: Sequence[Occurrence],
    preferred_days: Sequence[int],
    day: date,
    drought_waterings: frozenset[OccurrenceId] = frozenset(),
) -> bool:
    preferred = day.isoweekday() in preferred_days
    for item in items:
        if item.state not in OPEN_STATES:
            continue
        if reached_latest(item, day):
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
) -> tuple[date, ...]:
    """The care days in from_date .. from_date + days - 1.

    A day is a care day when an open item has reached its latest day or is overdue, or when it is a
    preferred weekday (ISO 1-7) and a watering, check or reservoir item is inside its window. A chore
    alone never makes a care day before its latest day. `drought_waterings` names the drought-tolerant
    waterings, which a preferred day never pulls before their due day.
    """
    return tuple(
        day
        for offset in range(days)
        if is_care_day(
            items, preferred_days, day := from_date + timedelta(days=offset), drought_waterings
        )
    )
