"""Spreading calibration checks over days (care-rules.md section 7.4), as a pure function."""

from __future__ import annotations

from collections import Counter
from collections.abc import Hashable, Mapping, Sequence
from datetime import date, timedelta

from plantnurse.domain.ids import PlantId


def assign_days[K: Hashable](
    fixed: Mapping[date, int],
    movable: Sequence[tuple[date, PlantId, K]],
    today: date,
    per_day: int,
) -> dict[K, date]:
    """Give each (ideal day, plant, key) the first day from max(ideal, today) with room.

    `fixed` is how many calibration checks are already due on each day and cannot move (today and
    earlier). The order is stable: by ideal day, then plant ID, so the excess of a crowded day moves to
    the next day with room and a plant never jumps ahead of a lower ID.
    """
    load = Counter(fixed)
    out: dict[K, date] = {}
    for ideal, _plant, key in sorted(movable, key=lambda m: (m[0], m[1])):
        day = max(ideal, today)
        while load[day] >= per_day:
            day += timedelta(days=1)
        load[day] += 1
        out[key] = day
    return out
