"""Lapse (care-rules.md 7.11): which open items were left in 3 care messages that were delivered."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, timedelta

from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import DeliveryReason, DeliveryState, NudgeKind, NudgeState
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import Nudge, NudgeStore
from plantnurse.domain.services import Occurrence
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows.lapse import (
    PROTOCOL_PREFIX,
    can_lapse,
    counts_from,
    has_lapsed,
    is_watch_candidate,
)
from plantnurse.engine.nudge_planning.content import occurrence_plants


def listed_ids(message: Nudge) -> frozenset[OccurrenceId]:
    """What the message showed: an item behind a More button was not shown, so it is no ignored round
    (care-rules.md 7.11; content stored before the cap has no `more`, all of it was shown)."""
    return frozenset(o for o, _ in occurrence_plants(message.content, shown_only=True))


async def sent_care_messages(
    store: NudgeStore, since: date, wanted: Callable[[Nudge], bool] = lambda m: True
) -> list[Nudge]:
    """Released care messages from `since` on that `wanted` and that at least one member received."""
    out = []
    for message in await store.released_care_messages(since):
        if wanted(message) and any(
            d.state is DeliveryState.sent for d in await store.deliveries(message.id)
        ):
            out.append(message)
    return out


async def _not_a_pest_protocol(advisor: CareAdvisor | None, item: Occurrence) -> bool:
    """A pest_check that is not the plant's active pest protocol's own inspection is the new-to-home
    watch's; without a care advisor nothing can be told, so it is left alone."""
    if not is_watch_candidate(item):
        return True
    if advisor is None:
        return False
    view = await advisor.active_pest_protocol(item.plant_id)
    return view is None or f"{PROTOCOL_PREFIX}{view.protocol_id}" != item.source_ref


async def lapsing_items(
    store: NudgeStore,
    advisor: CareAdvisor | None,
    items: Sequence[Occurrence],
    today: date,
    cut_over: date,
) -> list[Occurrence]:
    """The open items ignored in LAPSE_AFTER_ROUNDS delivered care messages on or after `cut_over`."""
    candidates = [
        o
        for o in items
        if can_lapse(o) and o.earliest_on <= today and await _not_a_pest_protocol(advisor, o)
    ]
    if not candidates:
        return []
    wanted = {o.id for o in candidates}
    since = max(
        cut_over,
        min(counts_from(o) for o in candidates),
        today - timedelta(days=k.LAPSE_LOOKBACK_DAYS),
    )
    rounds = {
        m.local_date: listed_ids(m)
        for m in await sent_care_messages(store, since, lambda m: bool(listed_ids(m) & wanted))
    }
    return [o for o in candidates if has_lapsed(o, rounds)]


async def carried_ids(store: NudgeStore, day: date) -> frozenset[OccurrenceId]:
    """The items of yesterday's care message that the cut-off cancelled: this morning they make a care
    day (care-rules.md 7.9)."""
    for message in await store.nudges_on(day - timedelta(days=1), NudgeKind.care_message):
        if (
            message.state is NudgeState.cancelled
            and message.cancel_reason is DeliveryReason.cut_off
        ):
            return frozenset(o for o, _ in occurrence_plants(message.content))  # all it named
    return frozenset()
