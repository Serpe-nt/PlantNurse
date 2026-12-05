"""Scenario B: balcony frost and rain (T52a).

The balcony of the canonical household holds basil (minimum 10 C), rosemary (minimum -5 C, drought-tolerant)
and the sheltered pelargonium (minimum 3 C). The weather is the recorded Open-Meteo forecast with overlays
(tests/e2e/care_nudges/fixtures_1/*.json): a mild December, a frost night, a rainy afternoon.

The tests that need the household's weather refresh at an exact minute call Weather.sync(force=True). That skips
the 3 h gate between syncs on purpose: the gate is not under test there, and without it the refresh would wait
for the scheduler's next Interval tick, up to 3 h later. One test, test_b_frost_alert_through_the_scheduled_sync,
reaches the same alert through the scheduled weather.sync job alone (no forced sync, fine ticks).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from typing import Any

from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    DecisionAction,
    NudgeKind,
    NudgeState,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    TaskState,
    UrgentAlertKind,
    WateringSensitivity,
)
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.nudges import FrostPayload, Nudge, NudgeStore, UrgentAlertContent
from plantnurse.domain.services import NewOccurrence
from tests.e2e.care_nudges.helpers_1 import (
    decisions_on,
    ensure_species,
    print_traffic,
    script_species_by_name,
    set_weather,
)
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output
from tests.fakes.household import seed_cycles

DAY1, DAY2, DAY3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
Factory = Callable[..., AbstractAsyncContextManager[Harness]]
SPECIES = {
    "ocimum": (10.0, WateringSensitivity.moisture_loving),
    "salvia": (-5.0, WateringSensitivity.drought_tolerant),
    "pelargonium": (3.0, WateringSensitivity.average),
}


def mentions(nickname: str) -> Callable[[dict[str, Any]], bool]:
    return lambda body: nickname in json.dumps(body)


async def balcony(
    h: Harness, *, extra: tuple[str, ...] = (), weather: tuple[str, ...] = ("mild_december.json",)
) -> dict[str, int]:
    """Basil, rosemary and the pelargonium (and any extra plant), the profiles stored, rosemary past
    calibration and due, the AI saying water for rosemary and check first for the others."""
    script_species_by_name(h, SPECIES)
    h.ai.script(
        "daily_decision",
        ok(decision_output(action=DecisionAction.water, review_in_days=1)),
        repeat=True,
        match=mentions("Rosemary"),
    )
    h.ai.script(
        "daily_decision",
        ok(decision_output(action=DecisionAction.check_first, review_in_days=1)),
        repeat=True,
    )
    set_weather(h, *weather)  # before the household is loaded: placing a plant makes the first sync
    ids = dict(await h.load_household(only=["basil", "rosemary", "pelargonium", *extra]))
    await ensure_species(h, ["Ocimum basilicum", "Salvia rosmarinus", "Pelargonium"])
    await seed_cycles(
        h.services, "rosemary", 3, 14, h.clock.now() - timedelta(days=14), clock=h.clock
    )
    return ids


def frost_alerts(nudges: tuple[Nudge, ...]) -> list[Nudge]:
    return [
        n
        for n in nudges
        if n.kind is NudgeKind.urgent_alert
        and isinstance(n.content, UrgentAlertContent)
        and n.content.payload.kind is UrgentAlertKind.frost
    ]


async def frost_night(h: Harness) -> None:
    """06:00 of day 1 to 23:30: the forecast then drops to 11.5 C (basil's minimum 10 C plus 1.5) from
    midnight until 10:00; the refresh at 23:30 sees it. The refresh is forced: it skips the 3 h gate between
    syncs on purpose, so the alert time is a minute the test chooses (the scheduled path has its own test)."""
    await h.advance_to(h.local(DAY1, 23, 25))
    set_weather(h, "mild_december.json", "frost_overlay.json")
    await h.advance_to(h.local(DAY1, 23, 30))
    await h.container.get(Weather).sync(force=True)  # the household's refresh at 23:30
    await h.advance_by(
        timedelta(seconds=DEFAULTS.tick_seconds)
    )  # the scheduler's next tick releases it


async def test_b_frost_alert_goes_out_at_once_inside_quiet_hours(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        ids = await balcony(h)
        store = h.container.get(NudgeStore)
        await frost_night(h)
        alerts = frost_alerts(await store.nudges_on(DAY1) + await store.nudges_on(DAY2))
        assert [n.plant_id for n in alerts] == [
            ids["basil"]
        ]  # rosemary and pelargonium stay above theirs
        alert = alerts[0]
        assert alert.state is NudgeState.released
        assert (
            h.local(DAY1, 23, 30) <= alert.release_at <= h.local(DAY1, 23, 31)
        )  # at once, whatever the hour (22:00-07:00 is quiet)
        assert isinstance(alert.content, UrgentAlertContent)
        payload = alert.content.payload
        assert isinstance(payload, FrostPayload)
        assert payload.species_min_c == 10.0 and payload.forecast_min_c == 11.5
        deliveries = await store.deliveries(alert.id)
        assert sorted(d.member_id for d in deliveries) == sorted([ids["alex"], ids["anna"]])
        for d in deliveries:
            assert d.sent_at is not None
            assert h.local(DAY1, 23, 30) <= d.sent_at <= h.local(DAY1, 23, 32)
        for member in (h.alex, h.anna):
            frost = [m for m in member.received() if "Frost warning" in m.text]
            assert len(frost) == 1 and "Basil" in frost[0].text
            assert member.telegram_id in h.chats_called()
        h.assert_private_only()
        print_traffic(h, "test_b_frost_alert_goes_out_at_once_inside_quiet_hours")


async def test_b_frost_alert_per_member_switch(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        ids = await balcony(h)
        await h.services.users.set_switches(  # Anna switches her own urgent alerts off
            await h.actor_of(h.anna), MemberId(ids["anna"]), urgent_alerts=False
        )
        store = h.container.get(NudgeStore)
        await frost_night(h)
        (alert,) = frost_alerts(await store.nudges_on(DAY1) + await store.nudges_on(DAY2))
        assert [d.member_id for d in await store.deliveries(alert.id)] == [ids["alex"]]
        assert [m for m in h.anna.received() if "Frost" in m.text] == []
        assert len([m for m in h.alex.received() if "Frost warning" in m.text]) == 1
        print_traffic(h, "test_b_frost_alert_per_member_switch")


async def test_b_frost_alert_is_not_repeated_by_the_next_evaluation(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        ids = await balcony(h)
        store = h.container.get(NudgeStore)
        await frost_night(h)
        await h.advance_to(h.local(DAY2, 8, 30))
        assert (await h.services.inventory.plant(PlantId(ids["basil"]))).id == ids["basil"]
        alerts = frost_alerts(await store.nudges_on(DAY1) + await store.nudges_on(DAY2))
        assert len(alerts) == 1, [(n.idempotency_key, n.release_at) for n in alerts]
        for member in (h.alex, h.anna):
            assert len([m for m in member.received() if "Frost warning" in m.text]) == 1
        print_traffic(h, "test_b_frost_alert_is_not_repeated_by_the_next_evaluation")


async def test_b_frost_alert_through_the_scheduled_sync(e2e_factory: Factory) -> None:
    """No forced sync: the forecast changes at 23:25 and the scheduled weather.sync job (an Interval job, 3 h
    gate) fetches it at its next boundary (found with fine ticks; after 03:35 and before 05:05 here, so before the
    06:00 evaluation); the alert goes out at that moment, inside quiet hours, because frost is urgent."""
    async with e2e_factory(load=False) as h:
        ids = await balcony(h)
        store = h.container.get(NudgeStore)
        await h.advance_to(h.local(DAY1, 23, 25))
        assert frost_alerts(await store.nudges_on(DAY1) + await store.nudges_on(DAY2)) == []
        fetched = h.weather.requests.count("forecast")
        set_weather(h, "mild_december.json", "frost_overlay.json")
        await h.advance_to(h.local(DAY2, 3, 35), fine=True)
        # no refresh yet: the job's next boundary is later, so nothing is known about the frost
        assert h.weather.requests.count("forecast") == fetched
        assert frost_alerts(await store.nudges_on(DAY1) + await store.nudges_on(DAY2)) == []
        await h.advance_to(
            h.local(DAY2, 5, 5), fine=True
        )  # the scheduled refresh falls before 06:00
        assert h.weather.requests.count("forecast") == fetched + 1
        alerts = frost_alerts(await store.nudges_on(DAY1) + await store.nudges_on(DAY2))
        assert [n.plant_id for n in alerts] == [ids["basil"]], [
            (n.plant_id, n.release_at) for n in alerts
        ]
        (alert,) = alerts
        assert alert.state is NudgeState.released
        # raised by a scheduled sync after the swap, released at once (inside quiet hours, 22:00-07:00)
        assert h.local(DAY2, 3, 35) < alert.release_at <= h.local(DAY2, 5, 5)
        deliveries = await store.deliveries(alert.id)
        assert sorted(d.member_id for d in deliveries) == sorted([ids["alex"], ids["anna"]])
        assert all(
            d.sent_at is not None
            and alert.release_at <= d.sent_at <= alert.release_at + timedelta(minutes=15)
            for d in deliveries  # the next scheduler tick sends it (Interval ticks are 10 min apart)
        )
        for member in (h.alex, h.anna):
            assert len([m for m in member.received() if "Frost warning" in m.text]) == 1
        print_traffic(h, "test_b_frost_alert_through_the_scheduled_sync")


async def test_b_overdue_critical_alert_is_held_until_quiet_hours_end(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        ids = await balcony(h, extra=("calathea",))
        store = h.container.get(NudgeStore)
        calathea = PlantId(ids["calathea"])
        assert (await h.services.inventory.plant(calathea)).status is PlantStatus.critical
        await h.advance_to(h.local(DAY1, 22, 59))
        before = {m.name: len(m.received()) for m in h.members}
        # a follow-up of the critical plant that is already two days past its original latest day
        await h.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=calathea,
                kind=TaskKind.follow_up,
                origin=TaskOrigin.diagnosis_follow_up,
                due_on=DAY1 - timedelta(days=3),
                earliest_on=DAY1 - timedelta(days=3),
                latest_on=DAY1 - timedelta(days=2),
                idempotency_key="e2e:b:overdue-critical",
            ),
        )
        await h.advance_to(h.local(DAY1, 23, 0))
        (alert,) = [
            n
            for n in await store.nudges_on(DAY1)
            if n.kind is NudgeKind.urgent_alert and n.plant_id == calathea
        ]
        assert isinstance(alert.content, UrgentAlertContent)
        assert alert.content.payload.kind is UrgentAlertKind.overdue_trouble
        assert alert.release_at == h.local(DAY2, 7, 0)  # held for the end of quiet hours
        assert alert.state is NudgeState.planned
        await h.advance_to(h.local(DAY2, 6, 59))
        assert {m.name: len(m.received()) for m in h.members} == before  # nothing in the night
        assert (await store.get(alert.id)).state is NudgeState.planned
        await h.advance_to(h.local(DAY2, 7, 0))
        await h.advance_by(timedelta(seconds=DEFAULTS.tick_seconds))
        assert (await store.get(alert.id)).state is NudgeState.released
        deliveries = await store.deliveries(alert.id)
        assert len(deliveries) == 2
        for d in deliveries:
            assert d.sent_at is not None and h.local(DAY2, 7, 0) <= d.sent_at <= h.local(DAY2, 7, 5)
        for member in (h.alex, h.anna):
            assert len(member.received()) == before[member.name] + 1
            assert "Calathea" in member.received()[-1].text
        print_traffic(h, "test_b_overdue_critical_alert_is_held_until_quiet_hours_end")


async def test_b_rain_postpones_the_exposed_rosemary(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        ids = await balcony(h)
        rosemary, pelargonium = PlantId(ids["rosemary"]), PlantId(ids["pelargonium"])
        engine = h.container.get(Engine)
        await h.advance_to(h.local(DAY1, 16, 0))
        # before the rain: rosemary (past calibration, overdue) may be watered
        assert (await engine.guarded_advice(rosemary)).action is DecisionAction.water
        waterings_before = [r.id for r in await h.care_rows("rosemary", CareKind.water)]
        readings_before = len(await h.services.care.readings(rosemary, include_voided=True))
        cycle_before = await h.services.care.care_cycle(rosemary)
        care_rows_before = len(await h.care_rows("rosemary"))

        # 3.5 mm fell on the balcony between 11:00 and 16:00; the refresh at 17:00 measures it (forced: skips
        # the 3 h gate on purpose, as in frost_night)
        set_weather(h, "mild_december.json", "rain_afternoon.json")
        await h.advance_to(h.local(DAY1, 17, 0))
        await h.container.get(Weather).sync(force=True)
        await h.advance_by(timedelta(minutes=35))  # the re-evaluation the rain queued

        events = await h.services.care.environment_events(rosemary)
        assert len(events) == 1 and events[0].amount_mm is not None and events[0].amount_mm >= 2.0
        assert (
            await h.services.care.environment_events(pelargonium) == ()
        )  # sheltered: nothing inferred
        decision = next(
            d
            for d in sorted(await decisions_on(h, DAY1), key=lambda d: d.id)
            if d.plant_id == rosemary and d.superseded_at is None
        )
        assert decision.proposed_action is DecisionAction.water  # what the AI said
        assert decision.action is DecisionAction.check_first  # what the rain guard let through
        advice = await engine.guarded_advice(rosemary)
        assert (
            advice.action is DecisionAction.check_first and advice.check_kind is CheckKind.whole_pot
        )
        assert any("rained" in hold.reason for hold in advice.holds if hold.kind == "water")
        advice_pel = await engine.guarded_advice(pelargonium)
        assert not any("rained" in hold.reason for hold in advice_pel.holds)
        # it is asked for a check, and no watering task stays open
        opens = await h.services.tasks.open_for_plant(rosemary)
        assert [o.kind for o in opens if o.kind in (TaskKind.water, TaskKind.check)] == [
            TaskKind.check
        ]
        assert all(o.state is TaskState.open for o in opens)
        # rain is no reading, no watering and no new cycle
        assert [r.id for r in await h.care_rows("rosemary", CareKind.water)] == waterings_before
        assert len(await h.services.care.readings(rosemary, include_voided=True)) == readings_before
        assert (await h.services.care.care_cycle(rosemary)).started_by == cycle_before.started_by
        assert len(await h.care_rows("rosemary")) == care_rows_before
        print_traffic(h, "test_b_rain_postpones_the_exposed_rosemary")
