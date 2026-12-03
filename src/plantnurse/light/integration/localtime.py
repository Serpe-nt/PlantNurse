"""Sub-steps to household-local calendar days (the only place a time zone is used)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from plantnurse.light import constants as geometry

SUBSTEPS_PER_HOUR = geometry.SUBSTEPS_PER_HOUR


@dataclass(frozen=True, eq=False)
class LocalDays:
    """Local dates of flat sub-step midpoints: `index` points into `dates` (ascending)."""

    dates: tuple[date, ...]
    index: NDArray[np.intp]
    expected_substeps: NDArray[np.intp]  # per date: 12 x its length in hours (23, 24 or 25)


def day_length_hours(local_date: date, tz: str) -> float:
    """Length of a local calendar day in hours (23 or 25 on a daylight-saving change)."""
    zone = ZoneInfo(tz)
    start = datetime(local_date.year, local_date.month, local_date.day, tzinfo=zone)
    nxt = local_date + timedelta(days=1)
    end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=zone)
    return (end.timestamp() - start.timestamp()) / 3600.0


def local_days(mid_ns: NDArray[np.int64], tz: str) -> LocalDays:
    """Group UTC instants (ns since the epoch, any shape, flattened) by household-local date."""
    flat = np.asarray(mid_ns, dtype=np.int64).reshape(-1)
    idx = pd.DatetimeIndex(flat, tz="UTC").tz_convert(tz).tz_localize(None).normalize()
    codes, uniques = pd.factorize(idx, sort=True)
    dates = tuple(ts.date() for ts in pd.DatetimeIndex(uniques))
    expected = np.array(
        [round(day_length_hours(d, tz) * SUBSTEPS_PER_HOUR) for d in dates], dtype=np.intp
    )
    return LocalDays(dates, codes.astype(np.intp), expected)
