"""Conformance suites for Weather and Light (light-weather.md, Conformance).

Base classes without a `Test` prefix: a subclass supplies the `subject` fixture
(`tests.contracts.subject.Subject`). Checks go through the protocols and the arrange hooks only and never
assume a fake's scripted values.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import pytest

from plantnurse.clock import ManualClock, local_to_utc
from plantnurse.domain.enums import (
    LightBand,
    LightClass,
    RoomKind,
    StandingRiskKind,
    SunTolerance,
    UnavailableReason,
    UrgentAlertKind,
    Wall,
    WeatherCondition,
)
from plantnurse.domain.errors import NotAvailable, NotFound, ValidationFailed
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.light_weather import (
    ATTRIBUTION_COPERNICUS,
    ATTRIBUTION_OPEN_METEO,
    GeocodeCandidate,
    HeatmapComputing,
    HeatmapNotAvailable,
    HeatmapReady,
    Light,
    RoomFrame,
    Weather,
    WeatherHour,
    WindowFrame,
    light_band,
)
from tests.contracts.subject import Subject

FIXTURE = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "contracts"
    / "fixtures"
    / "room_frame_east_west.json"
)
ZONE = "Europe/Berlin"
LAT, LON, ELEV = 50.0, 8.0, 100.0
CLASS_PAIRS = {
    LightClass.low_light: (0.5, 1.5),
    LightClass.medium: (1.0, 3.0),
    LightClass.bright_indirect: (2.0, 5.0),
    LightClass.some_direct_sun: (4.0, 8.0),
    LightClass.full_sun: (8.0, 15.0),
}


class WeatherArrange(Protocol):
    async def set_location(
        self, latitude: float, longitude: float, elevation_m: float, time_zone: str
    ) -> None: ...
    async def clear_location(self) -> None: ...
    def geocoder(self, candidates: Sequence[GeocodeCandidate] | None) -> None: ...
    async def hours(self, hours: Sequence[WeatherHour]) -> None: ...
    async def archive_ready(self) -> None: ...
    async def outdoor_plant(self, *, rain_exposed: bool = False) -> PlantId: ...
    async def indoor_plant(self) -> PlantId: ...


class LightArrange(Protocol):
    async def set_location(
        self, latitude: float, longitude: float, elevation_m: float, time_zone: str
    ) -> None: ...
    async def clear_location(self) -> None: ...
    async def room(
        self, room: RoomFrame, windows: Sequence[WindowFrame], *, kind: RoomKind = RoomKind.indoor
    ) -> RoomId: ...
    async def plant(
        self,
        room_id: RoomId,
        x_m: float | None,
        y_m: float | None,
        canopy_height_m: float,
        canopy_width_m: float = 0.3,
        *,
        monthly_dli: Sequence[float] | None = None,
    ) -> PlantId: ...
    async def move(
        self, plant_id: PlantId, x_m: float, y_m: float, canopy_height_m: float
    ) -> None: ...
    async def change_room(
        self, room_id: RoomId, room: RoomFrame, windows: Sequence[WindowFrame]
    ) -> None: ...
    async def weather_ready(self) -> None: ...


def _top_of_hour(now: datetime) -> datetime:
    return now.replace(minute=0, second=0, microsecond=0)


def make_hour(
    hour_end: datetime,
    now: datetime,
    *,
    forecast: bool,
    temperature_c: float = 15.0,
    cloud_cover: float = 50.0,
    wind_gusts_ms: float = 5.0,
    dni: float = 0.0,
    shortwave: float = 100.0,
    precipitation_mm: float = 0.0,
) -> WeatherHour:
    return WeatherHour(
        hour_end=hour_end,
        is_forecast=forecast,
        fetched_at=now,
        temperature_c=temperature_c,
        relative_humidity=60.0,
        precipitation_mm=precipitation_mm,
        cloud_cover=cloud_cover,
        wind_speed_ms=3.0,
        wind_gusts_ms=wind_gusts_ms,
        snow_depth_m=0.0,
        direct_radiation=dni,
        direct_normal_irradiance=dni,
        diffuse_radiation=50.0,
        shortwave_radiation=shortwave,
    )


def forecast_hours(
    now: datetime,
    *,
    temps: dict[int, float] | None = None,
    gusts: dict[int, float] | None = None,
    dni: dict[int, float] | None = None,
    base_temp: float = 15.0,
) -> list[WeatherHour]:
    """72 forecast hours ending base+1h ... base+72h (base: the top of the current hour)."""
    base = _top_of_hour(now)
    return [
        make_hour(
            base + timedelta(hours=i),
            now,
            forecast=True,
            temperature_c=(temps or {}).get(i, base_temp),
            wind_gusts_ms=(gusts or {}).get(i, 5.0),
            dni=(dni or {}).get(i, 0.0),
        )
        for i in range(1, 73)
    ]


def measured_hours(now: datetime, count: int, *, temperature_c: float = 10.0) -> list[WeatherHour]:
    """`count` measured hours ending at the top of the current hour and going back."""
    base = _top_of_hour(now)
    return [
        make_hour(base - timedelta(hours=i), now, forecast=False, temperature_c=temperature_c)
        for i in range(count)
    ]


def day_hours(day: date, zone: str, now: datetime, *, cloud_cover: float) -> list[WeatherHour]:
    z = ZoneInfo(zone)
    start = local_to_utc(day, time(0), z)
    end = local_to_utc(day + timedelta(days=1), time(0), z)
    n = int((end - start).total_seconds() // 3600)
    return [
        make_hour(
            start + timedelta(hours=i + 1),
            now,
            forecast=False,
            cloud_cover=cloud_cover,
            shortwave=120.0,
        )
        for i in range(n)
    ]


def _candidate(i: int) -> GeocodeCandidate:
    return GeocodeCandidate(
        city=f"City {i}",
        region=None,
        country="Germany",
        country_code="DE",
        latitude=50.123456 + i,
        longitude=8.987654 + i,
        elevation_m=100.0,
        time_zone=ZONE,
    )


class WeatherConformance:
    """Run with a `subject` fixture returning `Subject[Weather]` whose arrange is a `WeatherArrange`."""

    @staticmethod
    def _arr(subject: Subject[Weather]) -> WeatherArrange:
        arrange: WeatherArrange = subject.arrange
        return arrange

    async def _with_location(self, subject: Subject[Weather]) -> None:
        await self._arr(subject).set_location(LAT, LON, ELEV, ZONE)

    async def test_attributions_exact_with_and_without_location(
        self, subject: Subject[Weather]
    ) -> None:
        expected = (ATTRIBUTION_OPEN_METEO, ATTRIBUTION_COPERNICUS)
        assert expected == (
            "Weather data by Open-Meteo.com",
            "Generated using Copernicus Climate Change Service information",
        )
        await self._arr(subject).clear_location()
        assert subject.impl.attributions() == expected
        await self._with_location(subject)
        assert subject.impl.attributions() == expected

    async def test_search_limits_rounds_and_reports_unavailable(
        self, subject: Subject[Weather]
    ) -> None:
        weather, arrange = subject.impl, self._arr(subject)
        await self._with_location(subject)
        before = await weather.sync(force=True)
        arrange.geocoder([_candidate(i) for i in range(7)])
        found = await weather.search("  City  ")
        assert 1 <= len(found) <= 5
        for c in found:
            assert c.latitude == round(c.latitude, 2)
            assert c.longitude == round(c.longitude, 2)
        arrange.geocoder([])
        assert await weather.search("Nowhere") == ()
        with pytest.raises(ValidationFailed) as empty:
            await weather.search("   ")
        assert empty.value.field == "text"
        with pytest.raises(ValidationFailed) as long:
            await weather.search("x" * 101)
        assert long.value.field == "text"
        arrange.geocoder(None)
        with pytest.raises(NotAvailable) as down:
            await weather.search("Berlin")
        assert down.value.reason is UnavailableReason.service_unavailable
        after = await weather.sync(force=True)
        assert after.location_id == before.location_id  # searching stored nothing

    async def test_search_works_with_no_location(self, subject: Subject[Weather]) -> None:
        await self._arr(subject).clear_location()
        self._arr(subject).geocoder([_candidate(0)])
        assert len(await subject.impl.search("City")) == 1

    async def test_no_location_raises_not_available_everywhere(
        self, subject: Subject[Weather]
    ) -> None:
        weather, arrange = subject.impl, self._arr(subject)
        await self._with_location(subject)
        plant = await arrange.outdoor_plant()
        await arrange.clear_location()
        now = subject.clock.now()
        calls: list[Any] = [
            lambda: weather.forecast(36),
            lambda: weather.measured(now - timedelta(days=1), now),
            lambda: weather.summary(now.date() - timedelta(days=1)),
            lambda: weather.dark_months(),
            lambda: weather.heating_season(),
            lambda: weather.outdoor_alerts(plant, 5.0),
        ]
        for call in calls:
            with pytest.raises(NotAvailable) as err:
                await call()
            assert err.value.reason is UnavailableReason.no_location
        result = await weather.sync()
        assert result.requested is False
        assert result.location_id is None
        assert result.hours_written == 0

    async def test_sync_is_throttled_unless_forced(self, subject: Subject[Weather]) -> None:
        await self._with_location(subject)
        await subject.impl.sync()
        second = await subject.impl.sync()
        assert second.requested is False
        forced = await subject.impl.sync(force=True)
        assert forced.requested is True

    async def test_forecast_and_measured_windows(self, subject: Subject[Weather]) -> None:
        weather, clock = subject.impl, subject.clock
        await self._with_location(subject)
        now = clock.now()
        await self._arr(subject).hours([*forecast_hours(now), *measured_hours(now, 130)])
        for h in (1, 12, 36, 72):
            rows = await weather.forecast(h)
            assert rows, h
            assert all(r.is_forecast for r in rows)
            assert all(now < r.hour_end <= now + timedelta(hours=h) for r in rows)
            ends = [r.hour_end for r in rows]
            assert ends == sorted(set(ends))
        start, end = now - timedelta(hours=30), now
        rows = await weather.measured(start, end)
        assert rows
        assert all(not r.is_forecast and start < r.hour_end <= end for r in rows)
        ends = [r.hour_end for r in rows]
        assert ends == sorted(set(ends))
        for bad in (0, 73):
            with pytest.raises(ValidationFailed) as err:
                await weather.forecast(bad)
            assert err.value.field == "hours"
        with pytest.raises(ValidationFailed) as err2:
            await weather.measured(end, start)
        assert err2.value.field == "start"

    async def test_heating_season_threshold(self, subject: Subject[Weather]) -> None:
        weather, now = subject.impl, subject.clock.now()
        await self._with_location(subject)
        await self._arr(subject).hours(measured_hours(now, 120, temperature_c=11.9))
        cold = await weather.heating_season()
        assert cold.on is True
        assert cold.on == (cold.mean_temperature_c < 12.0)
        await self._arr(subject).hours(measured_hours(now, 120, temperature_c=12.0))
        mild = await weather.heating_season()
        assert mild.on is False
        assert mild.on == (mild.mean_temperature_c < 12.0)

    async def test_dark_months_shape(self, subject: Subject[Weather]) -> None:
        await self._with_location(subject)
        await self._arr(subject).archive_ready()
        months = await subject.impl.dark_months()
        assert list(months) == sorted(set(months))
        assert all(1 <= m <= 12 for m in months)
        assert len(months) < 12

    async def test_summary_condition_follows_cloud_cover(self, subject: Subject[Weather]) -> None:
        weather, now = subject.impl, subject.clock.now()
        await self._with_location(subject)
        await self._arr(subject).archive_ready()
        day = (now.astimezone(ZoneInfo(ZONE)).date()) - timedelta(days=2)
        for cover, expected in (
            (10.0, WeatherCondition.clear),
            (24.9, WeatherCondition.clear),
            (25.0, WeatherCondition.partly_cloudy),
            (69.9, WeatherCondition.partly_cloudy),
            (70.0, WeatherCondition.overcast),
            (95.0, WeatherCondition.overcast),
        ):
            await self._arr(subject).hours(day_hours(day, ZONE, now, cloud_cover=cover))
            s = await weather.summary(day)
            assert s.condition is expected, cover
            assert s.mean_daytime_cloud_cover == pytest.approx(cover)
            if s.global_light_ratio is not None and s.low_light_day is not None:
                assert s.low_light_day == (s.global_light_ratio < 0.5)

    async def test_summary_without_every_hour_is_not_computed(
        self, subject: Subject[Weather]
    ) -> None:
        await self._with_location(subject)
        with pytest.raises(NotAvailable) as err:
            await subject.impl.summary(date(2020, 1, 1))
        assert err.value.reason is UnavailableReason.not_computed

    async def test_outdoor_alerts_for_an_indoor_plant_are_empty(
        self, subject: Subject[Weather]
    ) -> None:
        await self._with_location(subject)
        await self._arr(subject).hours(forecast_hours(subject.clock.now()))
        plant = await self._arr(subject).indoor_plant()
        assert await subject.impl.outdoor_alerts(plant, 5.0) == ()

    @pytest.mark.parametrize(
        ("hour", "temp", "expect_frost", "urgent"),
        [(3, 7.0, True, True), (3, 7.1, False, False), (20, 7.0, True, False)],
    )
    async def test_frost_alert_margin_and_urgency(
        self, subject: Subject[Weather], hour: int, temp: float, expect_frost: bool, urgent: bool
    ) -> None:
        weather, now = subject.impl, subject.clock.now()
        await self._with_location(subject)
        await self._arr(subject).hours(forecast_hours(now, temps={hour: temp}))
        plant = await self._arr(subject).outdoor_plant()
        alerts = await weather.outdoor_alerts(plant, 5.0)
        frost = [a for a in alerts if a.kind is UrgentAlertKind.frost]
        rows = await weather.forecast(36)
        first = next((r for r in rows if (r.temperature_c or 99.0) <= 7.0), None)
        assert bool(frost) == (first is not None) == expect_frost
        if frost:
            assert first is not None
            assert frost[0].urgent == (first.hour_end <= now + timedelta(hours=12)) == urgent
            assert frost[0].key == f"frost:{plant}:{frost[0].local_date.isoformat()}"
            assert frost[0].value == min(r.temperature_c or 99.0 for r in rows)
        assert alerts == await weather.outdoor_alerts(plant, 5.0)

    async def test_gust_and_heat_alerts(self, subject: Subject[Weather]) -> None:
        weather, now = subject.impl, subject.clock.now()
        await self._with_location(subject)
        plant = await self._arr(subject).outdoor_plant()
        await self._arr(subject).hours(forecast_hours(now, gusts={5: 16.6}))
        assert not [
            a for a in await weather.outdoor_alerts(plant, -50.0) if a.kind is UrgentAlertKind.gust
        ]
        await self._arr(subject).hours(forecast_hours(now, gusts={5: 16.67}))
        gust = [
            a for a in await weather.outdoor_alerts(plant, -50.0) if a.kind is UrgentAlertKind.gust
        ]
        assert len(gust) == 1
        assert gust[0].urgent is True
        await self._arr(subject).hours(forecast_hours(now, temps={6: 31.0}, dni={6: 650.0}))
        heat = [
            a for a in await weather.outdoor_alerts(plant, -50.0) if a.kind is UrgentAlertKind.heat
        ]
        rows = await weather.forecast(36)
        if heat:  # a heat alert implies an hour that is hot with strong beam
            assert any(
                (r.temperature_c or 0) >= 30.0 and (r.direct_normal_irradiance or 0) >= 600.0
                for r in rows
            )
            assert heat[0].key.startswith(f"heat:{plant}:")


# =================================================================================================
# Light
# =================================================================================================
SOUTH_WINDOW = WindowFrame(wall=Wall.C, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.85)
ROOM = RoomFrame(width_m=4.0, depth_m=5.0, height_m=2.6, rotation_deg=0.0)


def _local_month(clock: ManualClock, zone: str = ZONE) -> int:
    return clock.now().astimezone(ZoneInfo(zone)).month


class LightConformance:
    """Run with a `subject` fixture returning `Subject[Light]` whose arrange is a `LightArrange`."""

    @staticmethod
    def _arr(subject: Subject[Light]) -> LightArrange:
        arrange: LightArrange = subject.arrange
        return arrange

    async def _ready_plant(
        self,
        subject: Subject[Light],
        *,
        monthly_dli: Sequence[float] | None = None,
        x: float = 2.0,
        y: float = 1.0,
    ) -> tuple[RoomId, PlantId]:
        arrange = self._arr(subject)
        await arrange.set_location(LAT, LON, ELEV, ZONE)
        room = await arrange.room(ROOM, [SOUTH_WINDOW])
        plant = await arrange.plant(room, x, y, 0.8, monthly_dli=monthly_dli)
        await arrange.weather_ready()
        return room, plant

    # 1, 3
    async def test_thresholds_match_the_class_table(self, subject: Subject[Light]) -> None:
        for light_class, (survival, good) in CLASS_PAIRS.items():
            t = subject.impl.thresholds(light_class)
            assert t.light_class is light_class
            assert (t.survival_min, t.good_growth_min) == (survival, good)
            assert t.very_bright_from == pytest.approx(3 * good)

    async def test_light_band_boundaries(self, subject: Subject[Light]) -> None:
        for light_class, (survival, good) in CLASS_PAIRS.items():
            t = subject.impl.thresholds(light_class)
            assert light_band(survival, t) is LightBand.low
            assert light_band(survival - 1e-6, t) is LightBand.too_dark
            assert light_band(good, t) is LightBand.good
            assert light_band(3 * good, t) is LightBand.very_bright
            assert light_band(3.1 * good, t) is LightBand.very_bright

    # 2, 12
    async def test_verdict_is_the_band_of_the_six_brightest_months(
        self, subject: Subject[Light]
    ) -> None:
        _, plant = await self._ready_plant(subject)
        profile = await subject.impl.monthly_profile(plant)
        assert [m.month for m in profile.months] == list(range(1, 13))
        values = {m.month: m.dli_level for m in profile.months}
        top = sorted(values, key=lambda m: (-values[m], m))[:6]
        assert profile.brightest_months == tuple(sorted(top))
        assert profile.growing_season_dli == pytest.approx(
            sum(values[m] for m in top) / 6, rel=1e-9
        )
        for m in profile.months:
            assert m.dli_level >= 0 and m.dli_tilted >= 0 and 0 <= m.sun_hours <= 24
            assert m.exceedance.above_300 >= m.exceedance.above_500 >= m.exceedance.above_800 >= 0
        for light_class in LightClass:
            v = await subject.impl.light_verdict(plant, light_class, SunTolerance.medium)
            assert v.band is light_band(v.growing_season_dli, subject.impl.thresholds(light_class))
            assert v.growing_season_dli == pytest.approx(profile.growing_season_dli, rel=1e-9)
            assert v.brightest_months == profile.brightest_months
            month = _local_month(subject.clock)
            assert v.current_month == month
            assert v.current_month_dli == pytest.approx(
                profile.months[month - 1].dli_level, rel=1e-9
            )

    # 4
    async def test_winter_dark_does_not_open_a_low_light_risk(
        self, subject: Subject[Light]
    ) -> None:
        monthly = [2.0, 2.0, 2.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0, 2.0, 2.0, 0.1]
        _, plant = await self._ready_plant(subject, monthly_dli=monthly)
        subject.clock.set(datetime(2026, 12, 15, 12, 0, tzinfo=UTC))
        v = await subject.impl.light_verdict(plant, LightClass.medium, SunTolerance.low)
        assert v.band is not LightBand.too_dark
        basis = await subject.impl.light_risk_basis(plant, LightClass.medium, SunTolerance.low)
        assert StandingRiskKind.too_dark not in basis.risks

    # 5
    async def test_sun_tolerance_changes_only_scorch(self, subject: Subject[Light]) -> None:
        _, plant = await self._ready_plant(subject)
        verdicts = {
            t: await subject.impl.light_verdict(plant, LightClass.medium, t) for t in SunTolerance
        }
        base = verdicts[SunTolerance.none]
        for t, v in verdicts.items():
            assert v.band is base.band
            assert v.growing_season_dli == base.growing_season_dli
            assert v.current_month_dli == base.current_month_dli
            assert v.growing_season_sun_hours == base.growing_season_sun_hours
            assert (v.scorch_trigger is None) == (not v.scorch_risk)
            basis = await subject.impl.light_risk_basis(plant, LightClass.medium, t)
            assert (StandingRiskKind.scorch_risk in basis.risks) == v.scorch_risk
            assert (StandingRiskKind.too_dark in basis.risks) == (v.band is LightBand.too_dark)
        high = verdicts[SunTolerance.high]
        assert high.scorch_risk is False
        assert high.scorch_threshold_umol is None

    async def test_bands_follow_the_class_thresholds(self, subject: Subject[Light]) -> None:
        """A constant monthly DLI at 3.1 x good growth is very bright, exactly good growth is good, survival is low."""
        for light_class in LightClass:
            t = subject.impl.thresholds(light_class)
            for dli, band in (
                (3.1 * t.good_growth_min, LightBand.very_bright),
                (t.good_growth_min, LightBand.good),
                (t.survival_min, LightBand.low),
            ):
                _, plant = await self._ready_plant(subject, monthly_dli=[dli] * 12)
                v = await subject.impl.light_verdict(plant, light_class, SunTolerance.none)
                assert v.growing_season_dli == pytest.approx(dli, rel=1e-9)
                assert v.band is band, (light_class, dli)

    # 6
    async def test_not_available_and_not_found(self, subject: Subject[Light]) -> None:
        light, arrange = subject.impl, self._arr(subject)
        room, plant = await self._ready_plant(subject)
        bare = await arrange.plant(room, None, None, 0.5)
        outdoor_room = await arrange.room(
            RoomFrame(width_m=3.0, depth_m=2.0, height_m=2.0, rotation_deg=180.0),
            [],
            kind=RoomKind.outdoor,
        )
        outdoor_plant = await arrange.plant(outdoor_room, 1.0, 0.8, 0.5)
        with pytest.raises(NotAvailable) as err:
            await light.light_verdict(bare, LightClass.medium, SunTolerance.low)
        assert err.value.reason is UnavailableReason.no_placement
        with pytest.raises(NotAvailable) as err2:
            await light.compare_spots(outdoor_plant, LightClass.medium)
        assert err2.value.reason is UnavailableReason.outdoor
        with pytest.raises(NotFound):
            await light.light_verdict(PlantId(999_999), LightClass.medium, SunTolerance.low)
        with pytest.raises(NotFound):
            await light.evaluate_spot(RoomId(999_999), 1.0, 1.0, 0.5, 3)
        await arrange.clear_location()
        with pytest.raises(NotAvailable) as err3:
            await light.light_verdict(plant, LightClass.medium, SunTolerance.low)
        assert err3.value.reason is UnavailableReason.no_location
        view = await light.heatmap(room)
        assert isinstance(view, HeatmapNotAvailable)
        assert view.reason is UnavailableReason.no_location
        assert light.thresholds(LightClass.medium).survival_min == 1.0  # always answers

    # 7
    async def test_east_west_fixture(self, subject: Subject[Light]) -> None:
        if not FIXTURE.exists():
            pytest.fail(f"the shared fixture is missing: {FIXTURE}")
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        loc = data["location"]
        day = date.fromisoformat(data["local_date"])
        arrange = self._arr(subject)
        await arrange.set_location(
            loc["latitude"], loc["longitude"], loc["elevation_m"], loc["time_zone"]
        )
        for case in data["cases"]:
            frame = RoomFrame(
                width_m=case["room"]["width_m"],
                depth_m=case["room"]["depth_m"],
                height_m=case["room"]["height_m"],
                rotation_deg=case["room"]["rotation_deg"],
            )
            for w in case["windows"]:
                window = WindowFrame(
                    wall=Wall(w["wall"]),
                    offset_m=w["offset_m"],
                    width_m=w["width_m"],
                    height_m=w["height_m"],
                    sill_m=w["sill_m"],
                    reveal_depth_m=w["reveal_depth_m"],
                )
                room = await arrange.room(frame, [window])
                r = w["receiver"]
                spot = await subject.impl.evaluate_spot(
                    room, r["x_m"], r["y_m"], r["z_m"], 3, on=day
                )
                where = f"{case['id']}/{w['id']}"
                assert spot.beam_substeps >= w["expect"]["min_lit_substeps"], where
                assert spot.first_sun_utc is not None and spot.last_sun_utc is not None, where
                if w["expect"]["beam"] == "before_solar_noon_only":
                    assert spot.last_sun_utc < spot.solar_noon_utc, where
                else:
                    assert spot.first_sun_utc > spot.solar_noon_utc, where
                assert (await subject.impl.sun_path(day)).solar_noon_utc == spot.solar_noon_utc, (
                    where
                )

    def test_the_fixture_is_not_copied_under_tests(self, subject: Subject[Light]) -> None:
        tests_dir = Path(__file__).resolve().parents[1]
        copies = list(tests_dir.rglob("room_frame_east_west.json"))
        assert copies == [], (
            f"a copy of the shared fixture exists: {copies}; read {FIXTURE} instead"
        )

    # 8
    async def test_daily_light_is_written_once(self, subject: Subject[Light]) -> None:
        light = subject.impl
        await self._ready_plant(subject)
        today = subject.clock.now().astimezone(ZoneInfo(ZONE)).date()
        yesterday = today - timedelta(days=1)
        await light.compute_light(yesterday)
        again = await light.compute_light(yesterday)
        assert again.written == ()
        with pytest.raises(ValidationFailed) as err:
            await light.compute_light(today)
        assert err.value.field == "local_date"

    # 9
    async def test_heatmap_lifecycle(self, subject: Subject[Light]) -> None:
        light, arrange = subject.impl, self._arr(subject)
        room, _ = await self._ready_plant(subject)
        assert await light.request_heatmap(room) is True
        assert await light.request_heatmap(room) is False
        assert isinstance(await light.heatmap(room), HeatmapComputing)
        assert await light.process_heatmap_queue() == room
        ready = await light.heatmap(room)
        assert isinstance(ready, HeatmapReady)
        assert await light.request_heatmap(room) is False
        await arrange.change_room(room, ROOM.model_copy(update={"width_m": 4.5}), [SOUTH_WINDOW])
        computing = await light.heatmap(room)
        assert isinstance(computing, HeatmapComputing)
        assert computing.previous == ready.result
        outdoor = await arrange.room(
            RoomFrame(width_m=3.0, depth_m=2.0, height_m=2.0, rotation_deg=0.0),
            [],
            kind=RoomKind.outdoor,
        )
        for call in (
            lambda: light.request_heatmap(outdoor),
            lambda: light.heatmap(outdoor),
            lambda: light.suitable_spots(outdoor, LightClass.medium),
        ):
            with pytest.raises(ValidationFailed) as err:
                await call()
            assert err.value.field == "room_id"

    # 10
    async def test_suitable_and_compared_spots_obey_the_rating_rules(
        self, subject: Subject[Light]
    ) -> None:
        light, arrange = subject.impl, self._arr(subject)
        room, plant = await self._ready_plant(subject)
        second = await arrange.room(
            RoomFrame(width_m=3.0, depth_m=3.0, height_m=2.6, rotation_deg=90.0),
            [WindowFrame(wall=Wall.A, offset_m=0.5, width_m=1.0, height_m=1.2, sill_m=0.9)],
        )
        await light.request_heatmap(room)
        assert await light.process_heatmap_queue() == room
        cmp = await light.compare_spots(plant, LightClass.medium, sun_tolerance=SunTolerance.low)
        assert second in cmp.rooms_without_heatmap
        thresholds = light.thresholds(LightClass.medium)
        assert cmp.thresholds == thresholds
        values = [r.growing_season_dli for r in cmp.ranked]
        assert values == sorted(values, reverse=True)
        for r in cmp.ranked:
            assert r.band is light_band(r.growing_season_dli, thresholds)
            assert r.month_bands == tuple(
                light_band(m.dli_level, thresholds) for m in r.spot.months
            )
            assert r.suits == (r.band in (LightBand.good, LightBand.very_bright))
        assert cmp.current_is_brightest == (not any(v > cmp.current_dli * 1.10 for v in values))
        best = max(values, default=0.0)
        assert cmp.any_reaches_survival == (max(cmp.current_dli, best) >= thresholds.survival_min)
        assert cmp.any_reaches_good_growth == (
            max(cmp.current_dli, best) >= thresholds.good_growth_min
        )
        suitable = await light.suitable_spots(room, LightClass.medium)
        assert suitable.stale is False
        sv = [r.growing_season_dli for r in suitable.spots]
        assert sv == sorted(sv, reverse=True)
        await arrange.change_room(room, ROOM.model_copy(update={"depth_m": 5.5}), [SOUTH_WINDOW])
        assert (await light.suitable_spots(room, LightClass.medium)).stale is True

    # 11
    async def test_sun_path_relations(self, subject: Subject[Light]) -> None:
        arrange = self._arr(subject)
        await arrange.set_location(LAT, LON, ELEV, ZONE)
        path = await subject.impl.sun_path(date(2026, 6, 21))
        assert path.samples
        times = [s.at_utc for s in path.samples]
        assert times == sorted(times)
        assert all(s.elevation_deg > 0 for s in path.samples)
        assert path.max_elevation_deg >= max(s.elevation_deg for s in path.samples)
        assert path.sunrise_utc is not None and path.sunset_utc is not None
        assert path.sunrise_utc < path.solar_noon_utc < path.sunset_utc
        await arrange.set_location(78.0, 15.0, 0.0, "Arctic/Longyearbyen")
        polar = await subject.impl.sun_path(date(2026, 12, 21))
        assert polar.samples == ()
        assert polar.max_elevation_deg == polar.max_elevation_deg  # not NaN

    # 12
    async def test_outlook_starts_with_the_current_month(self, subject: Subject[Light]) -> None:
        _, plant = await self._ready_plant(subject)
        out = await subject.impl.outlook(plant, LightClass.medium, SunTolerance.low)
        assert len(out.months) == 12
        start = _local_month(subject.clock)
        assert [m.month for m in out.months] == [(start - 1 + i) % 12 + 1 for i in range(12)]
        thresholds = subject.impl.thresholds(LightClass.medium)
        for m in out.months:
            assert m.month_band is light_band(m.dli_level, thresholds)
        years = [m.year for m in out.months]
        assert years == sorted(years)

    async def test_evaluate_spot_relations_and_validation(self, subject: Subject[Light]) -> None:
        light = subject.impl
        room, _ = await self._ready_plant(subject)
        spot = await light.evaluate_spot(room, 2.0, 1.0, 0.8, 6)
        assert (
            (spot.first_sun_utc is None) == (spot.beam_substeps == 0) == (spot.last_sun_utc is None)
        )
        if spot.first_sun_utc and spot.last_sun_utc:
            assert spot.first_sun_utc <= spot.last_sun_utc
        with pytest.raises(ValidationFailed) as err:
            await light.evaluate_spot(room, 2.0, 1.0, 0.8, 13)
        assert err.value.field == "month"
        with pytest.raises(ValidationFailed) as err2:
            await light.evaluate_spot(room, 9.0, 1.0, 0.8, 6)
        assert err2.value.field == "x"
        with pytest.raises(ValidationFailed) as err3:
            await light.evaluate_spot(room, 2.0, 1.0, 0.8, 6, on=date(2026, 7, 1))
        assert err3.value.field == "on"

    async def test_recent_light_validates_days(self, subject: Subject[Light]) -> None:
        _, plant = await self._ready_plant(subject)
        for bad in (0, 32):
            with pytest.raises(ValidationFailed) as err:
                await subject.impl.recent_light(plant, LightClass.medium, bad)
            assert err.value.field == "days"
        recent = await subject.impl.recent_light(plant, LightClass.medium, 7)
        assert (recent.mean_dli_level is None) == (recent.days == ())
