"""The quiet-week note, the claim question and the admin notice when nobody can be told."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.domain.enums import DeliveryReason, NudgeKind, NudgeState, TaskKind
from plantnurse.domain.nudges import NoRecipientPayload, QuietWeekContent
from plantnurse.domain.services import Household, SettingsUpdate
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.support import past_calibration

DAY1 = date(2026, 12, 1)


def day(n: int) -> date:
    return DAY1 + timedelta(days=n)


async def quiet_household(nw: NudgeWorld) -> None:
    """One plant with nothing due for two weeks: no care day, so no member hears from the app."""
    plant = await past_calibration(nw.w, sensitivity=None)  # no species: no chores
    nw.quiet_decisions()
    await nw.settle()
    await nw.occurrence(plant, TaskKind.water, due=day(11), earliest=day(10), latest=day(11))
    await nw.w.drain()


async def walk(nw: NudgeWorld, first: int, last: int) -> None:
    for n in range(first, last + 1):
        await nw.day_at(day(n), 6)
        await nw.day_at(day(n), 8)


# -- the quiet-week note ---------------------------------------------------------------------------


async def test_seven_silent_days_with_nothing_overdue_give_exactly_one_note_on_day_eight(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await quiet_household(nw)
    await walk(nw, 0, 7)  # eight days counting the first: seven silent days after it
    assert await nw.store.nudges_on(day(7), NudgeKind.quiet_week_note) == ()
    await walk(nw, 8, 8)
    notes = await nw.nudges(NudgeKind.quiet_week_note, day(8))
    admin, anna = await nw.members()
    assert sorted(n.idempotency_key for n in notes) == [
        f"quiet_week_note:2026-12-09:{admin}",
        f"quiet_week_note:2026-12-09:{anna}",
    ]
    assert all(
        n.state is NudgeState.released and n.release_at == nw.local(day(8), 8) for n in notes
    )
    content = notes[0].content
    assert isinstance(content, QuietWeekContent)
    assert (content.next_care_day, content.plant_count) == (day(11), 1)
    assert len(nw.sink.handed) == 2 and {d.member_id for _, d in nw.sink.handed} == {admin, anna}
    await walk(nw, 9, 10)  # the note ended the silent stretch
    assert len(nw.sink.handed) == 2


async def test_with_the_household_setting_off_there_is_no_note(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await quiet_household(nw)
    await nw.w.container.get(Household).update_settings(
        nw.w.admin, SettingsUpdate(quiet_week_note_on=False)
    )
    await walk(nw, 0, 9)
    assert nw.sink.handed == [] and await nw.nudges(NudgeKind.quiet_week_note, day(8)) == ()


async def test_an_overdue_item_stops_the_note(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await quiet_household(nw)
    await walk(nw, 0, 7)
    await nw.day_at(day(8), 6)
    nw.at(7, 30, day=day(8))
    plant = (await nw.w.inventory.plants())[0].id
    await nw.occurrence(plant, TaskKind.water, due=day(7), latest=day(7))  # overdue on day 8
    await nw.w.drain()
    (care,) = await nw.nudges(NudgeKind.care_message, day(8))
    await nw.store.cancel(care.id, DeliveryReason.nothing_open)
    await nw.day_at(day(8), 8)
    assert await nw.nudges(NudgeKind.quiet_week_note, day(8)) == ()


# -- the claim question ----------------------------------------------------------------------------


async def claimed_at(nw: NudgeWorld, hour: int) -> int:
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    occ = await nw.occurrence(
        plant, TaskKind.water, earliest=nw.w.today, latest=day(3)
    )  # no care day
    await nw.w.drain()
    await nw.set_clock_time(hour)
    await nw.w.tasks.claim(nw.anna, occ)
    await nw.w.drain()
    return int(occ)


async def test_a_claim_expiring_at_14_00_asks_only_the_claimant(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    occ = await claimed_at(nw, 12)
    await nw.set_clock_time(13, 59)
    assert await nw.nudges(NudgeKind.claim_question) == ()
    await nw.set_clock_time(14)
    (question,) = await nw.nudges(NudgeKind.claim_question)
    assert question.content.occurrence_id == occ  # type: ignore[union-attr]
    assert question.release_at == nw.local(nw.w.today, 14)
    _, anna = await nw.members()
    assert [(n.id, d.member_id) for n, d in nw.sink.handed] == [(question.id, anna)]
    await nw.set_clock_time(14, 30)
    assert len(nw.sink.handed) == 1  # asked once


async def test_a_claim_expiring_at_23_00_is_asked_at_07_00(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await claimed_at(nw, 21)
    await nw.set_clock_time(23)
    (question,) = await nw.nudges(NudgeKind.claim_question)
    assert question.release_at == nw.local(day(1), 7) and nw.sink.handed == []
    await nw.set_clock_time(6, 59, day=day(1))
    assert nw.sink.handed == []
    await nw.set_clock_time(7, day=day(1))
    assert len(nw.sink.handed) == 1


async def test_a_claimant_with_care_messages_off_is_not_asked(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    await claimed_at(nw, 12)
    _, anna = await nw.members()
    await nw.switches(anna, care=False, urgent=True)
    await nw.set_clock_time(14)
    assert await nw.nudges(NudgeKind.claim_question) == () and nw.sink.handed == []


async def test_an_answered_claim_is_not_asked_about_any_more(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    occ = await claimed_at(nw, 21)
    await nw.set_clock_time(23)
    await nw.w.tasks.answer_claim(nw.anna, occ, watered=False)  # type: ignore[arg-type]
    await nw.w.drain()
    await nw.set_clock_time(7, day=day(1))
    (question,) = await nw.nudges(NudgeKind.claim_question, day(0))
    assert question.state is NudgeState.cancelled and nw.sink.handed == []


# -- nobody to tell --------------------------------------------------------------------------------


async def test_the_admin_is_told_once_after_48_hours_with_nobody_to_tell(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    occ = await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(9)
    admin, anna = await nw.members()
    await nw.switches(anna, care=False, urgent=False)
    await nw.switches(admin, care=False, urgent=False)  # the list is empty from 09:00
    since = nw.clock.now()
    await nw.set_clock_time(9, day=day(1))  # 24 hours
    nw.clock.set(since + timedelta(hours=47, minutes=59))
    await nw.settle()
    assert await nw.store.nudges_on(day(2), NudgeKind.admin_notice) == ()
    nw.clock.set(since + timedelta(hours=48))
    await nw.settle()
    (notice,) = await nw.nudges(NudgeKind.admin_notice, day(2))
    assert isinstance(notice.content.payload, NoRecipientPayload)  # type: ignore[union-attr]
    assert (notice.content.payload.occurrence_id, notice.content.payload.since) == (occ, since)  # type: ignore[union-attr]
    told = [(n.id, d.member_id) for n, d in nw.sink.handed if n.kind is NudgeKind.admin_notice]
    assert told == [(notice.id, admin)]  # the admin only, whatever their switches
    nw.clock.advance(timedelta(hours=6))
    await nw.settle()
    assert len(await nw.nudges(NudgeKind.admin_notice, day(2))) == 1
    assert len(await nw.delivered(NudgeKind.admin_notice)) == 1


async def test_a_member_becoming_eligible_again_restarts_the_clock(nudge_world: NudgeWorld) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    nw.quiet_decisions()
    await nw.settle()
    await nw.occurrence(plant, TaskKind.water, latest=nw.w.today)
    await nw.w.drain()
    await nw.set_clock_time(9)
    admin, anna = await nw.members()
    await nw.switches(anna, care=False, urgent=True)
    await nw.switches(admin, care=False, urgent=True)
    await nw.set_clock_time(9, day=day(1))  # a day of silence
    await nw.switches(anna, care=True, urgent=True)
    await nw.set_clock_time(
        9, day=day(2)
    )  # 48 hours after the first start, but someone is eligible
    assert await nw.nudges(NudgeKind.admin_notice, day(2)) == ()
