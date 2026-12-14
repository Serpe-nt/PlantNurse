"""Which open items can lapse (care-rules.md 7.11) and how many care messages they were left in."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from plantnurse.domain.enums import CHORE_KINDS, TaskKind, TaskOrigin
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.services import Occurrence
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.care_days import RISK_PHOTO_PREFIX


def can_lapse(item: Occurrence) -> bool:
    """A chore of the recurrence, an intake question, a risk fix or a risk photo. Never a watering,
    check, reservoir item, water change, flush, episode photo, follow-up, checkpoint or pest-protocol item."""
    if item.kind in CHORE_KINDS:
        return item.origin is TaskOrigin.recurrence
    if item.kind is TaskKind.photo_request:
        return (item.source_ref or "").startswith(RISK_PHOTO_PREFIX)
    return item.kind in (TaskKind.intake_question, TaskKind.risk_fix)


def ignored_rounds(item: Occurrence, rounds: Mapping[date, frozenset[OccurrenceId]]) -> int:
    """Released care messages on a local date on or after the item's current earliest_on that listed it."""
    return sum(1 for day, ids in rounds.items() if day >= item.earliest_on and item.id in ids)


def has_lapsed(item: Occurrence, rounds: Mapping[date, frozenset[OccurrenceId]]) -> bool:
    return can_lapse(item) and ignored_rounds(item, rounds) >= k.LAPSE_AFTER_ROUNDS
