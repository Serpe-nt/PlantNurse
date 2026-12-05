"""Scenario Q: weather stays out of indoor care.

An all-indoor household lives through the recorded rain week (2.5 mm an hour for eight days, frost nights,
gusts; tests/e2e/system/fixtures_2/forecast_rain_week.json). Nothing outdoor happens: no alert, no inferred
rain event, and no watering estimate moves.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import CareKind, NudgeKind, UrgentAlertKind
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.nudges import NudgeStore
from tests.e2e.system.helpers_2 import HarnessFactory, script_species, serve_forecast, traffic_hash
from tests.fakes.household import seed_cycles

INDOOR = ["monstera", "fern", "orchid"]
WEATHER_ALERTS = {UrgentAlertKind.frost, UrgentAlertKind.heat, UrgentAlertKind.gust}
OUTDOOR_EVENTS = {"weather_alert", "environment_recorded"}
RAIN_DAYS = [date(2026, 12, d) for d in (4, 8)]


async def test_rain_week_changes_nothing_indoors(e2e_factory: HarnessFactory) -> None:
    async with e2e_factory(load=False) as h:
        script_species(h)
        ids = await h.load_household(only=INDOOR)
        await seed_cycles(
            h.services, "monstera", 3, 7, h.clock.now() - timedelta(days=7), clock=h.clock
        )
        plants = [PlantId(ids[k]) for k in INDOOR]
        engine, weather = h.container.get(Engine), h.container.get(Weather)
        store = h.container.get(NudgeStore)
        await h.tick()  # a dry first morning: the weather, the archive and the light arrive
        serve_forecast(h, "forecast_rain_week.json")  # and now the rain week starts
        estimates = {p: await engine.estimate(p) for p in plants}
        entries = {p: await h.services.care.entries(p, include_voided=True) for p in plants}

        for day in RAIN_DAYS:  # the rain week, a noon tick at a time (each tick syncs the weather)
            await h.advance_to(h.local(day, 12, 0), exact=False)

        # the rain really was recorded and measured: the week's weather is in the store
        measured = await weather.measured(h.local(date(2026, 12, 1)), h.local(date(2026, 12, 8)))
        assert sum(hour.precipitation_mm or 0.0 for hour in measured) > 100.0
        assert min(hour.temperature_c or 0.0 for hour in measured) <= -5.0  # the frost nights too
        assert max(hour.wind_gusts_ms or 0.0 for hour in measured) >= 16.67  # and the gusts

        # no outdoor alert: none from Weather, no event, no nudge of the urgent kind on any day
        for p in plants:
            assert await weather.outdoor_alerts(p, 10.0) == ()
        kinds = {r.event_type for r in await h.query(select(OutboxRow))}
        assert not kinds & OUTDOOR_EVENTS, kinds & OUTDOOR_EVENTS
        assert "weather_synced" in kinds  # the sync did run
        day = date(2026, 12, 1)
        while day <= date(2026, 12, 9):
            sent = await store.nudges_on(day)
            for n in sent:
                if n.kind is NudgeKind.urgent_alert:
                    assert n.content.payload.kind not in WEATHER_ALERTS, (
                        day,
                        n.content,
                    )  # overdue care is not weather
            day += timedelta(days=1)

        # no inferred event: no environment event on any plant; no care entry appeared by itself
        for p in plants:
            assert await h.services.care.environment_events(p) == ()
            assert await h.services.care.entries(p, include_voided=True) == entries[p]
        waterings = [
            r for r in await h.care_rows("monstera", CareKind.water) if r.voided_at is None
        ]
        assert len(waterings) == 4  # the seeded cycles only: the rain watered nothing

        # no change to any watering estimate
        for p in plants:
            assert await engine.estimate(p) == estimates[p], p
        h.assert_logs_clean_of_members()
        print("TRAFFIC Q", traffic_hash(h))
