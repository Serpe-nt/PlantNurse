"""Release: catching up, the cut-off, quiet hours, eligibility at release, retries and the missing sink."""

from __future__ import annotations

import logging
from datetime import date, time, timedelta

import pytest

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import (
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    NudgeState,
    TaskKind,
)
from plantnurse.domain.nudges import (
    DeliveryFailed,
    DeliveryUncertain,
    NudgeSink,
)
from plantnurse.domain.services import Household, SettingsUpdate, Users
from tests.engine.nudge_planning.conftest import NudgeWorld, occurrences_of_content
from tests.engine.support import past_calibration

NEXT = date(2026, 12, 2)


async def planned_message(nw: NudgeWorld, *, hour: int = 7) -> int:
    """A care message planned for today (one must-do item), the clock at `hour`, nothing released."""
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    occ = await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    nw.at(hour)
    return int(occ)


async def test_planning_that_finishes_after_downtime_releases_the_message_at_once(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.set_clock_time(11, 30)  # the process was down since the evening before
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert message.release_at == nw.local(nw.w.today, 11, 30)
    assert message.state is NudgeState.released and len(nw.sink.handed) == 2


async def test_a_message_not_released_by_the_cut_off_is_cancelled_and_comes_next_morning(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    household = nw.w.container.get(Household)
    await household.update_settings(nw.w.admin, SettingsUpdate(preferred_care_days=(2,)))  # Tuesday
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    occ = await nw.occurrence(
        plant, TaskKind.water, earliest=nw.w.today, latest=nw.w.today + timedelta(days=3)
    )
    await nw.w.drain()
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert occ in [int(i.occurrence_id) for g in message.content.rooms for i in g.items]  # type: ignore[union-attr]
    nw.at(20, 10)  # the release job did not run all day
    await nw.w.container.jobs.get("engine.release").fn(nw.clock.now())
    cancelled = await nw.store.get(message.id)
    assert (
        cancelled.state is NudgeState.cancelled
        and cancelled.cancel_reason is DeliveryReason.cut_off
    )
    assert {d.state for d in await nw.store.deliveries(message.id)} == {DeliveryState.skipped}
    assert nw.sink.handed == []
    # Wednesday is not a preferred day and nothing is at its latest day: the carry rule makes it one
    await nw.day_at(NEXT, 6)
    tomorrow = await nw.care_message(NEXT)
    assert tomorrow is not None and tomorrow.release_at == nw.local(NEXT, 8)
    assert occ in [int(i.occurrence_id) for g in tomorrow.content.rooms for i in g.items]  # type: ignore[union-attr]
    await nw.day_at(NEXT, 8)
    assert len(nw.sink.handed) == 2


async def test_nothing_is_planned_after_the_cut_off(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    nw.at(20, 5)
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    assert await nw.care_message() is None


async def test_a_stored_care_round_inside_quiet_hours_releases_at_the_end_of_quiet_hours(
    nudge_world: NudgeWorld, caplog: pytest.LogCaptureFixture
) -> None:
    nw = nudge_world
    await nw.set_setting_row(care_round_time=time(23, 0))  # the service would refuse this
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    with caplog.at_level(logging.WARNING):
        await nw.w.drain()
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert message.release_at == nw.local(nw.w.today, 7)
    assert "care_round_in_quiet_hours" in caplog.text
    nw.at(6, 59)
    await nw.settle()
    assert nw.sink.handed == []
    await nw.set_clock_time(7)
    assert len(nw.sink.handed) == 2


async def test_a_routine_nudge_inside_quiet_hours_is_left_planned(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await planned_message(nw)
    (message,) = await nw.nudges(NudgeKind.care_message)
    await nw.set_setting_row(
        care_round_time=time(8, 0), quiet_hours_start=time(7, 0), quiet_hours_end=time(9, 0)
    )
    nw.at(8, 0)
    await nw.settle()
    assert (await nw.store.get(message.id)).state is NudgeState.planned and nw.sink.handed == []


async def test_a_member_whose_switch_went_off_or_who_was_removed_is_skipped_not_sent_to(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await planned_message(nw)
    admin, anna = await nw.members()
    await nw.switches(admin, care=False, urgent=True)
    await nw.set_clock_time(8)
    (message,) = await nw.nudges(NudgeKind.care_message)
    deliveries = {d.member_id: d for d in await nw.store.deliveries(message.id)}
    assert deliveries[admin].state is DeliveryState.skipped
    assert deliveries[admin].reason is DeliveryReason.switch_off
    assert deliveries[anna].state is DeliveryState.sent
    assert [d.member_id for _, d in nw.sink.handed] == [anna]


async def test_a_member_removed_between_planning_and_release_gets_a_skipped_delivery(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await planned_message(nw)
    _, anna = await nw.members()
    await nw.w.container.get(Users).remove_member(nw.w.admin, anna, purge_conversations=False)
    await nw.w.drain()
    await nw.set_clock_time(8)
    (message,) = await nw.nudges(NudgeKind.care_message)
    gone = next(d for d in await nw.store.deliveries(message.id) if d.member_id == anna)
    assert gone.state is DeliveryState.skipped and gone.reason is DeliveryReason.not_member
    assert all(d.member_id != anna for _, d in nw.sink.handed) and len(nw.sink.handed) == 1


async def test_a_member_with_care_messages_off_gets_no_care_message_but_gets_an_urgent_alert(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    admin, anna = await nw.members()
    await nw.switches(anna, care=False, urgent=True)
    await planned_message(nw)
    plant = await past_calibration(nw.w)
    from plantnurse.domain.enums import UrgentAlertKind
    from plantnurse.domain.nudges import FrostPayload, UrgentAlerts

    now = nw.clock.now()
    await nw.w.container.get(UrgentAlerts).raise_alert(
        f"frost:{plant}:2026-12-01",
        UrgentAlertKind.frost,
        (plant,),
        FrostPayload(
            forecast_min_c=-2.0, species_min_c=None, first_cold_hour=now + timedelta(hours=3)
        ),
    )
    await nw.set_clock_time(8)
    care = {d.member_id for n, d in nw.sink.handed if n.kind is NudgeKind.care_message}
    alert = {d.member_id for n, d in nw.sink.handed if n.kind is NudgeKind.urgent_alert}
    assert care == {admin} and alert == {admin, anna}


async def test_an_uncertain_delivery_is_handed_over_once_more_and_then_left(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await planned_message(nw)
    admin, anna = await nw.members()
    nw.sink.script(DeliveryUncertain())  # the first handover (the admin's) is not confirmed
    await nw.set_clock_time(8)
    (message,) = await nw.nudges(NudgeKind.care_message)
    first = next(d for d in await nw.store.deliveries(message.id) if d.member_id == admin)
    assert first.state is DeliveryState.uncertain and first.attempts == 1
    assert len(nw.sink.handed) == 2  # the admin once, Anna once
    nw.clock.advance(DEFAULTS.nudge_retry_delay - timedelta(seconds=1))
    await nw.settle()
    assert len(nw.sink.handed) == 2  # not before the retry delay
    nw.sink.script(DeliveryUncertain())
    nw.clock.advance(timedelta(seconds=1))
    await nw.settle()
    assert [d.member_id for _, d in nw.sink.handed] == [admin, anna, admin]
    again = next(d for d in await nw.store.deliveries(message.id) if d.member_id == admin)
    assert again.state is DeliveryState.uncertain and again.attempts == 2
    nw.clock.advance(timedelta(hours=1))
    await nw.settle()
    assert len(nw.sink.handed) == 3  # handed over twice, never a third time


async def test_a_sink_that_raises_leaves_the_delivery_for_one_retry(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await planned_message(nw)
    nw.sink.script(RuntimeError("boom"))
    await nw.set_clock_time(8)
    (message,) = await nw.nudges(NudgeKind.care_message)
    states = sorted(d.state.value for d in await nw.store.deliveries(message.id))
    assert states == ["sent", "uncertain"]
    nw.clock.advance(DEFAULTS.nudge_retry_delay)
    await nw.settle()
    assert {d.state for d in await nw.store.deliveries(message.id)} == {DeliveryState.sent}


async def test_a_blocked_member_is_failed_and_never_retried(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await planned_message(nw)
    nw.sink.script(DeliveryFailed(reason=DeliveryReason.blocked))
    await nw.set_clock_time(8)
    nw.clock.advance(timedelta(hours=1))
    await nw.settle()
    assert len(nw.sink.handed) == 2
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert DeliveryState.failed in {d.state for d in await nw.store.deliveries(message.id)}


async def test_the_pages_of_an_occurrence_are_found_across_two_members_copies(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    occ = await planned_message(nw)
    await nw.set_clock_time(8)
    pages = await nw.store.pages_for_occurrence(occ)  # type: ignore[arg-type]
    admin, anna = await nw.members()
    assert [(p.member_id, p.page_no) for p in pages] == [(admin, 1), (anna, 1)]
    assert all(occ in p.occurrence_ids for p in pages)
    assert occurrences_of_content(await nw.store.get(pages[0].nudge_id)).count(occ) == 1


async def test_with_no_sink_the_tick_goes_on_and_the_deliveries_stay_pending(
    sinkless_world: NudgeWorld,
) -> None:
    nw = sinkless_world
    await planned_message(nw)
    await nw.set_clock_time(8)
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert (await nw.store.get(message.id)).state is NudgeState.released
    assert {d.state for d in await nw.store.deliveries(message.id)} == {DeliveryState.pending}
    await nw.set_clock_time(8, 1)  # the next tick is as quiet


async def test_a_delivery_still_pending_at_the_cut_off_is_skipped_not_sent(
    sinkless_world: NudgeWorld,
) -> None:
    nw = sinkless_world
    await planned_message(nw)
    await nw.set_clock_time(19, 59)  # released in time, but the bot is not there to take it
    (message,) = await nw.nudges(NudgeKind.care_message)
    assert message.state is NudgeState.released
    assert {d.state for d in await nw.store.deliveries(message.id)} == {DeliveryState.pending}
    nw.w.container.provide(NudgeSink, nw.sink)  # the bot arrives after the cut-off
    await nw.set_clock_time(20, 1)
    deliveries = await nw.store.deliveries(message.id)
    assert {(d.state, d.reason) for d in deliveries} == {
        (DeliveryState.skipped, DeliveryReason.cut_off)
    }
    assert nw.sink.handed == []


async def test_the_release_job_wakes_at_the_next_planned_release(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await planned_message(nw)
    job = nw.w.container.jobs.get("engine.release")
    assert job.wake is not None
    assert await job.wake(nw.clock.now()) == nw.local(nw.w.today, 8)
    await nw.set_clock_time(8)
    assert await job.wake(nw.clock.now()) is None
