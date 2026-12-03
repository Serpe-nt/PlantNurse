"""Open-Meteo replies to plain values: shapes, nulls, and the refusals that keep local time out."""

from __future__ import annotations

import copy
import itertools
from datetime import UTC, datetime
from typing import Any

import pytest

from plantnurse.weather.parse import (
    OpenMeteoError,
    parse_archive,
    parse_forecast,
    parse_geocoding,
)
from tests.weather.openmeteo import load


def test_forecast_fixture_parses_to_ascending_hours_stamped_with_the_hour_end() -> None:
    rows = parse_forecast(load("forecast_2026_03_dst.json"))
    assert len(rows) == 192
    assert rows[0].hour_end == datetime(2026, 3, 25, 0, 0, tzinfo=UTC)
    assert rows[-1].hour_end == datetime(2026, 4, 1, 23, 0, tzinfo=UTC)
    assert all(
        b.hour_end - a.hour_end == rows[1].hour_end - rows[0].hour_end
        for a, b in itertools.pairwise(rows)
    )
    assert rows[0].snow_depth_m == 0.05
    assert rows[30].snow_depth_m == 0.019


def test_nulls_stay_unknown() -> None:
    payload = load("forecast_2026_03_dst.json")
    payload["hourly"]["temperature_2m"][3] = None
    assert parse_forecast(payload)[3].temperature_c is None


def test_a_series_in_another_offset_is_refused() -> None:
    payload = load("forecast_2026_03_dst.json")
    payload["utc_offset_seconds"] = 3600  # a reply for a local-time request
    with pytest.raises(OpenMeteoError):
        parse_forecast(payload)


def _broken(mutate: Any) -> dict[str, Any]:
    payload = copy.deepcopy(load("forecast_2026_03_dst.json"))
    mutate(payload)
    return payload


@pytest.mark.parametrize(
    "mutate",
    [
        lambda p: p["hourly"].__setitem__("time", [str(t) for t in p["hourly"]["time"]]),
        lambda p: p["hourly"].__setitem__("temperature_2m", p["hourly"]["temperature_2m"][:-1]),
        lambda p: p["hourly"].pop("snow_depth"),
        lambda p: p["hourly"]["time"].reverse(),
        lambda p: p.pop("hourly"),
        lambda p: p["hourly"].__setitem__("cloud_cover", ["x"] * 192),
    ],
    ids=["iso-strings", "ragged", "missing-variable", "descending", "no-hourly", "text-values"],
)
def test_malformed_replies_are_refused(mutate: Any) -> None:
    with pytest.raises(OpenMeteoError):
        parse_forecast(_broken(mutate))


def test_archive_fixture_parses() -> None:
    rows = parse_archive(load("archive_two_days.json"))
    assert len(rows) == 48
    assert rows[0].hour_end == datetime(2025, 6, 21, tzinfo=UTC)
    assert rows[12].ghi is not None and rows[12].ghi > 100


def test_geocoding_keeps_five_rounds_and_orders_as_served() -> None:
    found = parse_geocoding(load("geocoding_berlin.json"))
    assert [c.country_code for c in found] == ["DE", "US", "US", "US", "ZA"]
    assert (found[0].latitude, found[0].longitude) == (52.52, 13.41)
    assert found[0].region == "Berlin"
    assert found[4].region is None and found[4].elevation_m == 0.0
    assert len(parse_geocoding(load("geocoding_berlin.json"), limit=2)) == 2


def test_geocoding_without_results_is_empty_and_incomplete_places_are_skipped() -> None:
    assert parse_geocoding(load("geocoding_none.json")) == ()
    payload = load("geocoding_berlin.json")
    del payload["results"][0]["timezone"]
    assert len(parse_geocoding(payload)) == 4
