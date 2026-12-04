"""Urgent alerts, escalation and the evening reminder."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.enums import (
    NudgeKind,
    NudgeState,
    PlantStatus,
    StatusSource,
    TaskKind,
    TaskOrigin,
    UrgentAlertKind,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import (
    EveningReminderContent,
    FrostPayload,
    Nudge,
    OverdueTroublePayload,
    PestsNearbyPayload,
    UrgentAlerts,
)
from tests.engine.nudge_planning.conftest import NudgeWorld, care_content
from tests.engine.support import past_calibration

MONDAY, TUESDAY, WEDNESDAY, THURSDAY = (
    date(2026, 11, 30),
    date(2026, 12, 1),
    date(2026, 12, 2),
    date(2026, 12, 3),
)


async def frost(nw: NudgeWorld, plant: PlantId, key: str | None = None) -> Nudge:
    now = nw.clock.now()
    return await nw.w.container.get(UrgentAlerts).raise_alert(
        key or f"frost:{plant}:2026-12-01",
        UrgentAlertKind.frost,
        (plant,),
        FrostPayload(
            forecast_min_c=-2.0, species_min_c=None, first_cold_hour=now + timedelta(hours=4)
        ),
    )


async def pests(nw: NudgeWorld, plant: PlantId, source: PlantId) -> Nudge:
    return await nw.w.container.get(UrgentAlerts).raise_alert(
        f"pests_nearby:{plant}:{source}",
        UrgentAlertKind.pests_nearby,
        (plant,),
        PestsNearbyPayload(pest_type=None, source_plant_id=source, occurrence_id=None),
    )


# -- urgent alerts ---------------------------------------------------------------------------------


async def test_a_frost_alert_at_23_00_goes_out_at_once_and_a_pest_alert_waits_for_07_00(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant, other = await past_calibration(nw.w), await past_calibration(nw.w)
    nw.at(23)
    await frost(nw, plant)
    await pests(nw, plant, other)
    await nw.settle()
    assert [n.kind for n, _ in nw.sink.handed] == [NudgeKind.urgent_alert] * 2  # frost, two members
    assert {n.content.payload.kind for n, _ in nw.sink.handed} == {UrgentAlertKind.frost}  # type: ignore[union-attr]
    nw.at(6, 59, day=WEDNESDAY)
    await nw.settle()
    assert len(nw.sink.handed) == 2
    await nw.set_clock_time(7, day=WEDNESDAY)
    assert len(nw.sink.handed) == 4


async def test_raising_the_same_alert_key_twice_creates_and_sends_one_alert(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.at(12)
    first, again = await frost(nw, plant), await frost(nw, plant)
    assert first.id == again.id
    await nw.settle()
    await nw.settle()
    assert len(await nw.nudges(NudgeKind.urgent_alert)) == 1 and len(nw.sink.handed) == 2


async def test_alerts_are_released_while_that_dates_evaluation_has_not_completed(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.at(5, 30)
    await frost(nw, plant)
    await nw.settle()
    assert await nw.w.events("evaluation_completed") == []
    assert len(nw.sink.handed) == 2


async def test_a_plant_that_failed_evaluation_is_listed_and_other_nudges_still_go_out(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    healthy = await past_calibration(nw.w)
    broken = await past_calibration(nw.w, status=PlantStatus.critical)
    original = nw.w.advisor.reply

    def reply(state):  # type: ignore[no-untyped-def]
        if state.plant_id == broken:
            raise RuntimeError("the advisor failed for this plant")
        return original(state)

    nw.w.advisor.reply = reply
    await nw.settle()  # 06:00: the morning evaluation, a failure default for one plant
    water = await nw.occurrence(healthy, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await frost(nw, healthy)
    await nw.set_clock_time(8)
    kinds = sorted(n.kind.value for n, _ in nw.sink.handed)
    assert kinds == ["care_message"] * 2 + ["urgent_alert"] * 2
    message = await nw.care_message()
    assert message is not None
    content = care_content(message)
    plants_in_message = {
        int(i.plant_id) for g in (*content.trouble, *content.rooms) for i in g.items
    }
    assert int(healthy) in plants_in_message
    trouble = {int(i.plant_id) for g in content.trouble for i in g.items}
    assert int(broken) in trouble  # "check first", in the trouble section
    assert water in [int(i.occurrence_id) for g in content.rooms for i in g.items]
    decision = await nw.w.store.current(broken, nw.w.today)
    assert decision is not None and decision.action.value == "check_first"


# -- escalation ------------------------------------------------------------------------------------


async def critical(nw: NudgeWorld) -> PlantId:
    plant = await past_calibration(nw.w)
    await nw.w.health.set_status(
        nw.w.admin, plant, PlantStatus.critical, reason="test", source=StatusSource.admin
    )
    return plant


async def test_a_critical_plants_overdue_check_becomes_one_urgent_alert_two_days_late(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    nw.quiet_decisions()
    plant = await critical(nw)
    average = await past_calibration(nw.w)
    await nw.settle()
    check = await nw.occurrence(
        plant, TaskKind.check, due=MONDAY, latest=MONDAY, origin=TaskOrigin.risk_fix
    )
    healthy_item = await nw.occurrence(average, TaskKind.water, due=MONDAY, latest=MONDAY)
    await nw.w.drain()
    await nw.set_clock_time(8)  # Tuesday: one day past
    assert await nw.nudges(NudgeKind.urgent_alert) == ()
    await nw.day_at(WEDNESDAY, 6)
    await nw.day_at(WEDNESDAY, 8)
    (alert,) = await nw.nudges(NudgeKind.urgent_alert, WEDNESDAY)
    assert alert.idempotency_key == f"urgent_alert:overdue_trouble:{check}"
    assert isinstance(alert.content.payload, OverdueTroublePayload)  # type: ignore[union-attr]
    assert alert.content.payload.original_latest_on == MONDAY and alert.state is NudgeState.released  # type: ignore[union-attr]
    assert healthy_item not in [
        n.content.payload.occurrence_id  # type: ignore[union-attr]
        for n in await nw.store.open_alerts(WEDNESDAY)
    ]
    await nw.day_at(THURSDAY, 6)
    await nw.day_at(THURSDAY, 8)
    assert [n.id for n in await nw.store.open_alerts(THURSDAY)] == [alert.id]
    assert await nw.nudges(NudgeKind.urgent_alert, THURSDAY) == ()
    assert len([n for n, _ in nw.sink.handed if n.kind is NudgeKind.urgent_alert]) == 2


async def test_escalation_counts_from_the_original_latest_day_after_a_snooze(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    nw.quiet_decisions()
    plant = await past_calibration(nw.w)  # healthy, average: one day of snooze
    await nw.settle()
    occ = await nw.occurrence(plant, TaskKind.water, latest=TUESDAY)
    await nw.w.tasks.snooze(nw.w.admin, occ, WEDNESDAY)
    await nw.w.health.set_status(
        nw.w.admin, plant, PlantStatus.critical, reason="test", source=StatusSource.admin
    )
    await nw.w.drain()
    await nw.day_at(WEDNESDAY, 8)
    assert await nw.nudges(NudgeKind.urgent_alert, WEDNESDAY) == ()
    await nw.day_at(THURSDAY, 6)
    (alert,) = await nw.nudges(
        NudgeKind.urgent_alert, THURSDAY
    )  # two days past TUESDAY, not past the snooze
    assert alert.idempotency_key == f"urgent_alert:overdue_trouble:{occ}"


async def test_an_alert_whose_occurrence_was_done_before_release_is_cancelled(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    nw.quiet_decisions()
    plant = await critical(nw)
    await nw.settle()
    check = await nw.occurrence(
        plant, TaskKind.check, due=MONDAY, latest=MONDAY, origin=TaskOrigin.risk_fix
    )
    await nw.w.drain()
    nw.at(5, 0, day=WEDNESDAY)  # quiet hours: the alert is raised but waits until 07:00
    await nw.w.container.jobs.get("engine.escalate").fn(nw.clock.now())
    (alert,) = await nw.nudges(NudgeKind.urgent_alert, WEDNESDAY)
    await nw.w.tasks.cancel(nw.w.admin, check, reason="done elsewhere")
    await nw.set_clock_time(7, day=WEDNESDAY)
    assert (await nw.store.get(alert.id)).state is NudgeState.cancelled
    assert [n for n, _ in nw.sink.handed if n.kind is NudgeKind.urgent_alert] == []


# -- the evening reminder --------------------------------------------------------------------------


async def test_a_care_message_released_at_17_30_suppresses_the_19_00_reminder(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    await nw.set_clock_time(17, 30)
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(17, 31)
    assert len(await nw.delivered(NudgeKind.care_message)) == 2
    await nw.set_clock_time(19)
    assert await nw.nudges(NudgeKind.evening_reminder) == ()


@pytest.mark.parametrize(("minute", "suppressed"), [(0, False), (1, True)])
async def test_the_reminder_gap_is_less_than_three_hours_before_the_reminder(
    nudge_world: NudgeWorld, minute: int, suppressed: bool
) -> None:
    """Released at 16:00 (exactly 3 h before 19:00): the reminder still goes; at 16:01: it does not."""
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    nw.at(16, minute)
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(16, minute)
    assert len(await nw.delivered(NudgeKind.care_message)) == 2
    await nw.set_clock_time(19)
    assert (await nw.nudges(NudgeKind.evening_reminder) == ()) is suppressed
    assert len(await nw.delivered(NudgeKind.evening_reminder)) == (0 if suppressed else 2)


async def test_a_care_message_released_at_08_00_does_not_and_a_claimed_item_still_appears(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    occ = await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(8)
    await nw.set_clock_time(18)
    await nw.w.tasks.claim(nw.anna, occ)  # a claim made at 18:00 is still active at 19:00
    await nw.w.drain()
    await nw.set_clock_time(19)
    (reminder,) = await nw.nudges(NudgeKind.evening_reminder)
    assert isinstance(reminder.content, EveningReminderContent)
    assert [int(i.occurrence_id) for g in reminder.content.rooms for i in g.items] == [int(occ)]
    assert reminder.release_at == nw.local(nw.w.today, 19)
    assert len(await nw.delivered(NudgeKind.evening_reminder)) == 2


async def test_with_no_must_do_item_open_there_is_no_reminder(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await past_calibration(nw.w)  # its watering is inside its window, not at its latest day
    nw.quiet_decisions()
    await nw.settle()
    await nw.set_clock_time(19)
    assert await nw.nudges(NudgeKind.evening_reminder) == ()


@pytest.mark.parametrize("hour", [20, 21])
async def test_a_reminder_that_would_be_late_is_not_planned(
    nudge_world: NudgeWorld, hour: int
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    nw.at(hour)
    await nw.w.container.jobs.get("engine.evening_reminder").fn(nw.clock.now())
    assert await nw.nudges(NudgeKind.evening_reminder) == ()
