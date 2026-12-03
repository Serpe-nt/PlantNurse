"""Heatmap results: one vectorised pass over the candidate spots, and the stored form."""

from __future__ import annotations

import zlib
from collections.abc import Sequence
from datetime import datetime

from plantnurse import light
from plantnurse.domain.ids import RoomId
from plantnurse.domain.light_weather import (
    ExceedanceHours,
    HeatmapResult,
    HeatmapSpot,
    SpotMonth,
)
from plantnurse.light import integration as li
from plantnurse.weather.pipeline import constants as K
from plantnurse.weather.pipeline.geometry import Candidate

ZLIB_LEVEL = 6  # the stored result is JSON, compressed


def encode(result: HeatmapResult) -> bytes:
    return zlib.compress(result.model_dump_json().encode(), ZLIB_LEVEL)


def decode(blob: bytes) -> HeatmapResult:
    return HeatmapResult.model_validate_json(zlib.decompress(blob))


def compute_result(
    room_id: RoomId,
    room: light.Room,
    room_table: light.RoomTable,
    candidates: Sequence[Candidate],
    bins: Sequence[li.MonthBin],
    *,
    key: str,
    archive_revision: int,
    now: datetime,
) -> HeatmapResult:
    """All twelve months of every candidate from one `evaluate_points` call (no per-spot tables)."""
    points = [(c.x_m, c.y_m, c.height_m) for c in candidates]
    months = li.evaluate_points(room, points, bins, room_table=room_table)
    spots = []
    for k, c in enumerate(candidates):
        spots.append(
            HeatmapSpot(
                kind=c.kind,
                x_m=c.x_m,
                y_m=c.y_m,
                height_m=c.height_m,
                window_id=c.window_id,
                window_facing=c.window_facing,
                window_distance_m=c.window_distance_m,
                plant_id=c.plant_id,
                months=tuple(
                    SpotMonth(
                        month=m + 1,
                        dli_level=max(0.0, float(months.dli_level[k, m])),
                        sun_hours=max(0.0, float(months.sun_hours[k, m])),
                        exceedance=ExceedanceHours(
                            above_300=max(0.0, float(months.exceedance[k, m, 0])),
                            above_500=max(0.0, float(months.exceedance[k, m, 1])),
                            above_800=max(0.0, float(months.exceedance[k, m, 2])),
                        ),
                    )
                    for m in range(12)
                ),
            )
        )
    return HeatmapResult(
        room_id=room_id,
        key=key,
        archive_revision=archive_revision,
        model_key=li.model_key(),
        computed_at=now,
        grid_m=K.HEATMAP_GRID_M,
        heights_m=tuple(h for h in K.HEATMAP_HEIGHTS_M if h <= room.height_m),
        spots=tuple(spots),
    )
