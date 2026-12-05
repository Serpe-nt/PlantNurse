"""Writes forecast_rain_week.json: the recorded December forecast of tests/e2e/fixtures/weather/ with one rain
week laid over it (run it to regenerate the file).

    uv run python tests/e2e/system/fixtures_2/generate_rain_week.py

Open-Meteo format, UTC, Unix timestamps. From 2026-11-30 23:00 UTC to 2026-12-08 23:00 UTC (the household days
1 to 8 December) it rains 2.5 mm an hour under a closed sky with no direct beam; the nights of 3 and 4 December
are frost (-6 C) and 2 to 4 December are gusty (20 m/s). Nothing else changes, so the heating season and the
daytime means stay as they are in the base file. The file is cut to 20 November to 14 December.
No randomness: the file never changes between runs.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).parent
BASE = HERE.parents[1] / "fixtures" / "weather" / "forecast.json"
FIRST = int(datetime(2026, 11, 20, tzinfo=UTC).timestamp())
LAST = int(datetime(2026, 12, 14, 23, tzinfo=UTC).timestamp())
RAIN_FROM = int(datetime(2026, 11, 30, 23, tzinfo=UTC).timestamp())
RAIN_TO = int(datetime(2026, 12, 8, 23, tzinfo=UTC).timestamp())
GUST_FROM = int(datetime(2026, 12, 2, tzinfo=UTC).timestamp())
GUST_TO = int(datetime(2026, 12, 5, tzinfo=UTC).timestamp())
FROST_NIGHTS = (3, 4)  # December days (UTC) whose hours 0 to 6 are frost


def build() -> dict[str, object]:
    base = json.loads(BASE.read_text())
    hourly = base["hourly"]
    keep = [i for i, t in enumerate(hourly["time"]) if FIRST <= t <= LAST]
    out = {name: [values[i] for i in keep] for name, values in hourly.items()}
    for i, t in enumerate(out["time"]):
        at = datetime.fromtimestamp(t, UTC)
        if RAIN_FROM <= t <= RAIN_TO:
            out["precipitation"][i] = 2.5
            out["cloud_cover"][i] = 100
            out["direct_radiation"][i] = 0
            out["direct_normal_irradiance"][i] = 0
            out["shortwave_radiation"][i] = min(
                out["shortwave_radiation"][i], out["diffuse_radiation"][i]
            )
            out["relative_humidity_2m"][i] = 97
        if GUST_FROM <= t < GUST_TO:
            out["wind_speed_10m"][i] = 12.0
            out["wind_gusts_10m"][i] = 20.0
        if at.month == 12 and at.day in FROST_NIGHTS and at.hour <= 6:
            out["temperature_2m"][i] = -6.0
    return {**base, "hourly": out}


if __name__ == "__main__":
    (HERE / "forecast_rain_week.json").write_text(json.dumps(build(), separators=(",", ":")) + "\n")
