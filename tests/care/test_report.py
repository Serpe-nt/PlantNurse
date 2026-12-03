"""The monthly health report: figures against a hand-built month, one report per month, notice and badge."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import pytest

from plantnurse.care.handlers import Handlers
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    Drainage,
    PlantStatus,
    ReportTrend,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import NotFound, Refused, ValidationFailed
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import CompletionInput, PlantFactsUpdate
from tests.care.conftest import BERLIN, CareWorld
from tests.care.helpers import event_count


@dataclass
class Month:
    """The plants and tasks of the hand-built November."""

    stable: PlantId
    falling: PlantId
    mending: PlantId
    growing: PlantId
    leaky: PlantId
    late_risk: PlantId
    mixed: PlantId
    on_edge: OccurrenceId
    late_edge: OccurrenceId
    after_end: OccurrenceId
    on_time: OccurrenceId
    late: OccurrenceId
    skipped: OccurrenceId
    system: OccurrenceId
    member: OccurrenceId


async def occurrence(w: CareWorld, plant_id: PlantId, kind: TaskKind, due: date) -> OccurrenceId:
    made = await w.advisor.d.occurrence(
        plant_id, kind, TaskOrigin.recurrence, due, f"test:{kind.value}:{due}"
    )
    return OccurrenceId(made.id)


async def done(w: CareWorld, occ: OccurrenceId) -> None:
    await w.tasks.complete(
        w.admin, occ, 0, CompletionInput(response=TaskResponse.done), operation_id=f"done-{occ}"
    )


async def build_november(w: CareWorld) -> Month:
    """October 20 to November 20, by hand: the tests say what each line is worth."""
    w.set_today(date(2026, 10, 20))
    stable, falling = await w.plant(), await w.plant()
    mending = await w.plant(status=PlantStatus.stressed)
    growing, leaky = await w.plant(), await w.plant(drainage=Drainage.no)
    mixed = await w.plant()
    await w.drain()
    w.set_today(date(2026, 11, 3))
    late_risk = await w.plant(drainage=Drainage.no)
    await w.advisor.evaluate_risks(late_risk)
    # five different kinds: a logged care entry resolves every open occurrence of its own kind
    on_time = await occurrence(w, stable, TaskKind.rotate, date(2026, 11, 5))
    late = await occurrence(w, stable, TaskKind.clean_leaves, date(2026, 11, 6))
    skipped = await occurrence(w, stable, TaskKind.mist, date(2026, 11, 7))  # never done
    system = await occurrence(w, stable, TaskKind.humidity_care, date(2026, 11, 8))
    member = await occurrence(w, stable, TaskKind.flush, date(2026, 11, 9))
    w.set_today(date(2026, 11, 5))
    await done(w, on_time)
    w.set_today(date(2026, 11, 10))
    await w.set_status(falling, PlantStatus.stressed)
    await w.tasks.supersede(SYSTEM, system)
    await w.tasks.cancel(w.admin, member, reason="not needed")
    # done on the latest day itself (on time), the day after (late), and after the month ended (skipped)
    on_edge = await occurrence(w, stable, TaskKind.isolate, date(2026, 11, 10))
    late_edge = await occurrence(w, stable, TaskKind.set_traps, date(2026, 11, 10))
    after_end = await occurrence(w, stable, TaskKind.pest_treatment, date(2026, 11, 28))
    edge = await w.tasks.get(on_edge)
    assert (
        edge.latest_on < date(2026, 11, 12)
        and (await w.tasks.get(late_edge)).latest_on == edge.latest_on
    )
    w.set_today(edge.latest_on)
    await done(w, on_edge)
    w.set_today(edge.latest_on + timedelta(days=1))
    await done(w, late_edge)
    w.set_today(date(2026, 11, 12))
    await w.set_status(mending, PlantStatus.healthy)
    w.set_today(date(2026, 11, 15))
    await w.health.record_growth(w.admin, growing)
    await w.health.record_growth(w.admin, mixed)
    await w.health.record_symptom(
        w.admin, mixed, SymptomKind.drooping
    )  # a positive sign and a new symptom
    await w.inventory.update_facts(w.admin, leaky, PlantFactsUpdate(drainage=Drainage.yes))
    await w.advisor.evaluate_risks(leaky)
    w.set_today(date(2026, 11, 20))
    await done(w, late)
    await w.drain()
    return Month(
        stable, falling, mending, growing, leaky, late_risk, mixed,
        on_edge, late_edge, after_end, on_time, late, skipped, system, member,
    )  # fmt: skip


async def test_the_report_reconciles_with_a_hand_built_month(world: CareWorld) -> None:
    w = world
    month = await build_november(w)
    w.set_today(date(2026, 12, 1))
    await done(w, month.after_end)  # done a day after the month closed
    report = await w.advisor.build_report("2026-11")
    # the engine plans its own occurrences for these plants too: count every one of the month by hand
    first, last = date(2026, 11, 1), date(2026, 11, 30)
    on_time: set[int] = set()
    late: set[int] = set()
    for occ in await w.tasks.resolved_between(first, last):
        if occ.state is TaskState.done:
            assert occ.resolved_at is not None
            day = occ.resolved_at.astimezone(BERLIN).date()
            (on_time if day <= occ.original_latest_on else late).add(occ.id)
    month_end = datetime.combine(date(2026, 12, 1), time(0), BERLIN)
    skipped = {
        occ.id
        for occ in await w.tasks.with_latest_between(first, last)
        if occ.resolved_at is None  # still open when the month ended
        or occ.resolved_at >= month_end  # or done only afterwards
        or (
            occ.state is TaskState.cancelled and occ.cancelled_by is not None
        )  # or dropped by a member
    }
    assert (report.done_on_time, report.done_late, report.skipped) == (
        len(on_time),
        len(late),
        len(skipped),
    )
    assert month.on_time in on_time and month.late in late
    assert month.skipped in skipped and month.member in skipped
    assert month.system not in skipped | on_time | late
    assert (
        month.on_edge in on_time and month.late_edge in late
    )  # the latest day itself is still on time
    assert month.after_end in skipped and month.after_end not in on_time | late
    trends = {p.plant_id: p.trend for p in report.plants}
    assert trends == {
        month.stable: ReportTrend.stable,
        month.falling: ReportTrend.declining,
        month.mending: ReportTrend.recovering,
        month.growing: ReportTrend.recovering,
        month.leaky: ReportTrend.stable,
        month.late_risk: ReportTrend.stable,
        month.mixed: ReportTrend.stable,  # a positive sign and a new symptom cancel out
    }
    by_plant = {p.plant_id: p for p in report.plants}
    assert (by_plant[month.falling].status_start, by_plant[month.falling].status_end) == (
        PlantStatus.healthy,
        PlantStatus.stressed,
    )
    assert (by_plant[month.mending].status_start, by_plant[month.mending].status_end) == (
        PlantStatus.stressed,
        PlantStatus.healthy,
    )
    assert [(c.plant_id, c.new_status) for c in report.status_changes] == [
        (month.falling, PlantStatus.stressed),
        (month.mending, PlantStatus.healthy),
    ]
    assert [r.plant_id for r in report.risks_opened] == [month.late_risk]
    assert [(r.plant_id, r.close_reason and r.close_reason.value) for r in report.risks_closed] == [
        (month.leaky, "condition_gone")
    ]
    assert report.headline == "November: 2 recovering, 4 stable, 1 declining."
    assert not any(p.declining_two_months for p in report.plants)


async def test_building_sends_nothing_and_one_month_makes_one_report(world: CareWorld) -> None:
    w = world
    await build_november(w)
    w.set_today(date(2026, 12, 1))
    handlers = Handlers(w.advisor)
    await handlers.job_monthly(w.clock.now())
    await handlers.job_monthly(w.clock.now())
    first = await w.advisor.build_report("2026-11")
    assert await w.advisor.build_report("2026-11") == first
    assert await w.advisor.latest_report() == first
    await w.drain()
    assert await event_count(w, "health_report_built") == 1
    assert w.alerts.calls == 0 and w.ai.calls == 0
    w.advance(days=40)  # time passing never changes a built month
    assert await w.advisor.build_report("2026-11") == first


async def test_the_notice_the_announcement_and_the_badge(world: CareWorld) -> None:
    w = world
    assert await w.advisor.report_ready() is None and await w.advisor.latest_report() is None
    await build_november(w)
    w.set_today(date(2026, 12, 1))
    await w.advisor.build_report("2026-11")
    notice = await w.advisor.report_ready()
    assert notice is not None and notice.month == "2026-11"
    assert await w.advisor.report_ready() == notice  # until announced, however often it is asked
    await w.advisor.mark_announced("2026-11")
    await w.advisor.mark_announced("2026-11")
    assert await w.advisor.report_ready() is None
    admin, helper = w.admin.member_id, w.helper.member_id
    assert admin is not None and helper is not None
    assert await w.advisor.report_unseen(admin) and await w.advisor.report_unseen(helper)
    await w.advisor.mark_seen(admin)
    assert not await w.advisor.report_unseen(admin) and await w.advisor.report_unseen(helper)
    await w.advisor.mark_seen(admin)  # twice is the same
    # a newer month brings the notice and the badge back
    w.set_today(date(2027, 1, 2))
    await w.advisor.build_report("2026-12")
    again = await w.advisor.report_ready()
    assert again is not None and again.month == "2026-12" and await w.advisor.report_unseen(admin)


async def test_a_month_must_be_over_and_well_formed(world: CareWorld) -> None:
    w = world
    w.set_today(date(2026, 12, 15))
    with pytest.raises(Refused):
        await w.advisor.build_report("2026-12")
    with pytest.raises(ValidationFailed):
        await w.advisor.build_report("2026-13")
    with pytest.raises(NotFound):
        await w.advisor.mark_announced("2026-11")
