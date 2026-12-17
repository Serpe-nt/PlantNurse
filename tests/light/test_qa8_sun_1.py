"""QA8: canopy width is rounded to the mm before sampling, so one cache key is one table."""

from __future__ import annotations

import numpy as np

from plantnurse.light import PlantPosition, Room, build_plant_table, plant_hash


def test_widths_in_one_mm_bucket_share_the_key_and_the_table() -> None:
    rm = Room(3.0, 3.0, 2.5, 0.0, 0.5)
    a = PlantPosition(1.5, 1.5, 0.5, 0.2996)
    b = PlantPosition(1.5, 1.5, 0.5, 0.300)
    assert plant_hash(rm, a) == plant_hash(rm, b)
    ta, tb = build_plant_table(rm, a), build_plant_table(rm, b)
    assert len(ta.samples) == len(tb.samples) == 3
    assert np.array_equal(ta.samples, tb.samples)
