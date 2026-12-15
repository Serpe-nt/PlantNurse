"""Which open items can lapse (care-rules.md 7.11) and how many care messages they were left in."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date

from plantnurse.domain.enums import CHORE_KINDS, TaskKind, TaskOrigin
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.services import Occurrence
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.care_days import RISK_PHOTO_PREFIX

PROTOCOL_PREFIX = "protocol:"  # source_ref care sets on a pest protocol's or the pest watch's items


def is_watch_candidate(item: Occurrence) -> bool:
    """A pest_check of a protocol: the new-to-home watch is one (the engine tells it from a pest
    protocol's own inspection by the plant's active pest protocol, which a watch is not)."""
    return (
        item.kind is TaskKind.pest_check
        and item.origin is TaskOrigin.pest_protocol
        and (item.source_ref or "").startswith(PROTOCOL_PREFIX)
    )


def can_lapse(item: Occurrence) -> bool:
    """A chore of the recurrence, the pest watch's inspection, an intake question, a risk fix, a risk
    photo or a seasonal advice item. Never a watering, check, reservoir item, water change, flush, episode
    photo, follow-up, checkpoint or another pest-protocol item."""
    if item.kind in CHORE_KINDS:
        return item.origin is TaskOrigin.recurrence or is_watch_candidate(item)
    if item.kind is TaskKind.photo_request:
        return (item.source_ref or "").startswith(RISK_PHOTO_PREFIX)
    return item.kind in (TaskKind.intake_question, TaskKind.risk_fix, TaskKind.seasonal_advice)


def counts_from(item: Occurrence) -> date:
    """Rounds on or after this day count: the due day, or the snoozed day when that is later."""
    return max(item.due_on, item.snoozed_until or item.due_on)


def ignored_rounds(item: Occurrence, rounds: Mapping[date, frozenset[OccurrenceId]]) -> int:
    """Care messages with a delivery, on a local date from `counts_from`, that listed the item."""
    start = counts_from(item)
    return sum(1 for day, ids in rounds.items() if day >= start and item.id in ids)


def has_lapsed(item: Occurrence, rounds: Mapping[date, frozenset[OccurrenceId]]) -> bool:
    return can_lapse(item) and ignored_rounds(item, rounds) >= k.LAPSE_AFTER_ROUNDS
