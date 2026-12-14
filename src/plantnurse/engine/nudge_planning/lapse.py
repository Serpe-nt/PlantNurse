"""Lapse (care-rules.md 7.11): which open items were left in 3 released care messages."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta

from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import Nudge, NudgeStore
from plantnurse.domain.services import Occurrence
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.lapse import can_lapse, has_lapsed
from plantnurse.engine.nudge_planning.content import occurrence_plants


def rounds_by_date(messages: Sequence[Nudge]) -> dict[date, frozenset[OccurrenceId]]:
    """The occurrences each released care message listed, by its local date (one message a day)."""
    return {m.local_date: frozenset(o for o, _ in occurrence_plants(m.content)) for m in messages}


async def lapsing_items(
    store: NudgeStore, items: Sequence[Occurrence], today: date
) -> list[Occurrence]:
    """The open items that have been ignored in LAPSE_AFTER_ROUNDS care messages."""
    candidates = [o for o in items if can_lapse(o) and o.earliest_on <= today]
    if not candidates:
        return []
    since = max(
        min(o.earliest_on for o in candidates), today - timedelta(days=k.LAPSE_LOOKBACK_DAYS)
    )
    rounds = rounds_by_date(await store.released_care_messages(since))
    return [o for o in candidates if has_lapsed(o, rounds)]
