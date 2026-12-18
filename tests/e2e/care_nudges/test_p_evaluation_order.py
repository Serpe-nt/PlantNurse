"""Scenario P: evaluation order (the settings rule, a crash half-way, the two clock-change days)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select

from plantnurse.db.models.engine import DecisionRow, JobRunRow, NudgeRow
from plantnurse.domain.enums import DecisionAction, NudgeKind
from plantnurse.domain.errors import Refused
from plantnurse.domain.ids import PlantId
from tests.e2e.care_nudges.helpers_2 import (
    ai_down,
    chore_due,
    jump_to,
    nudges,
    pid,
    seed_healthy,
    show_traffic,
    update_settings,
    water,
    world,
)
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY = date(2026, 12, 2)


async def runs(h: Harness, job: str, day: date) -> list[JobRunRow]:
    return await h.query(select(JobRunRow).where(JobRunRow.run_key == f"{job}:{day}"))


async def decisions(h: Harness, plant: PlantId, day: date) -> list[DecisionRow]:
    return await h.query(
        select(DecisionRow).where(DecisionRow.plant_id == plant, DecisionRow.local_date == day)
    )


async def test_settings_refuse_a_care_round_before_the_evaluation(e2e_factory: Factory) -> None:
    async with e2e_factory(household=[]) as h:
        before = await h.services.household.settings()
        assert before.evaluation_time == time(6, 0) and before.care_round_time == time(8, 0)
        # the evaluation may not be later than (or at) the care round, nor the care round earlier than it
        for field, value in (("evaluation_time", time(9, 0)), ("evaluation_time", time(8, 0))):
            try:
                await update_settings(h, **{field: value})
            except Refused as refused:
                assert refused.code == "evaluation_not_before_care_round"
            else:
                raise AssertionError(f"{field}={value} was accepted")
        await update_settings(h, quiet_hours_end=time(5, 0))  # so that 05:30 is outside quiet hours
        try:
            await update_settings(h, care_round_time=time(5, 30))
        except Refused as refused:
            assert refused.code == "evaluation_not_before_care_round"
        else:
            raise AssertionError("a care round before the evaluation was accepted")
        after = await h.services.household.settings()
        assert (after.evaluation_time, after.care_round_time) == (time(6, 0), time(8, 0))
        await update_settings(h, care_round_time=time(8, 30), evaluation_time=time(6, 30))  # fine
        await show_traffic(h, "p_settings")


async def test_a_crash_half_way_sends_nothing_until_every_plant_has_a_decision(
    e2e_factory: Factory,
) -> None:
    # the timeout turns a stuck await into a failure that names it (the whole test takes about 30 s)
    async with e2e_factory(household=["monstera", "sansevieria"]) as h, asyncio.timeout(240):
        ai_down(h)
        await seed_healthy(h, "monstera")
        await seed_healthy(h, "sansevieria", interval=14, last_days_ago=10)
        monstera, sansevieria = (PlantId(h.ids[k]) for k in ("monstera", "sansevieria"))
        await chore_due(h, "monstera", DAY)  # DAY is a care day by this item alone
        await h.advance_by(timedelta(minutes=45))  # the re-evaluations the entries queued
        # the first advisor call is answered; the next one blocks, as if the process died there
        water = ok(decision_output(action=DecisionAction.water, review_in_days=1))
        h.ai.available()
        gate_holder: dict[str, Any] = {}

        def block(body: dict[str, Any]) -> bool:
            if h.clock.now() < h.local(DAY, 6, 0).astimezone(UTC) or gate_holder.get("crashed"):
                return (
                    False  # the on-demand evaluations when the plants were added; the new process
                )
            if "Sansevieria</data>" not in str(body["messages"]):
                return False
            gate_holder.setdefault("gate", h.claude.hold("daily_decision"))
            return True

        h.ai.script("daily_decision", water, repeat=True, match=block)
        h.ai.script(
            "daily_decision",
            ok(decision_output(action=DecisionAction.check_first, review_in_days=1)),
            repeat=True,
        )
        await jump_to(h, h.local(DAY, 5, 59))
        run = asyncio.ensure_future(h.advance_to(h.local(DAY, 7, 0)))
        for _ in range(4000):  # until a call waits at the gate: the evaluation is half-way
            await asyncio.sleep(0.01)
            gate = gate_holder.get("gate")
            if gate is not None and gate.waiting:
                break
        else:
            raise AssertionError("the evaluation never reached a blocked advisor call")
        assert h.clock.now() < h.local(DAY, 8, 0).astimezone(UTC)
        decided = await h.query(select(DecisionRow).where(DecisionRow.local_date == DAY))
        assert [d.plant_id for d in decided] == [monstera], (
            "the first plant is decided, the second is not"
        )
        assert await h.query(select(NudgeRow)) == [], "no care message is planned half-way"
        gate_holder["crashed"] = True
        mark = len(h.claude.requests)
        run.cancel()  # the old process dies at the blocked call, before anything else happens
        await asyncio.gather(run, return_exceptions=True)
        await h.restart(crash=True)
        gate_holder["gate"].release()  # the hold is on the shared fake, not on the dead process
        # the new process finishes the evaluation: the remaining plants only
        await h.advance_to(h.local(DAY, 7, 30))
        decided_after = await h.query(select(DecisionRow).where(DecisionRow.local_date == DAY))

        assert sorted({d.plant_id for d in decided_after}) == sorted([monstera, sansevieria])
        # one current decision per plant. The restarted process also stores the missing species profiles
        # (QA8, ai.retry_profiles): the sansevieria's, and a genus profile that serves the monstera
        # (QA9 B071). Each is a species change, so engine.md section 3 rule 8 queues one re-evaluation
        # per plant, and its decision supersedes the first. The resumed morning run itself never
        # decides the plant decided before the crash again.
        current = [d for d in decided_after if d.superseded_at is None]
        assert sorted(d.plant_id for d in current) == sorted([monstera, sansevieria])
        assert len([d for d in decided_after if d.plant_id == monstera]) <= 2, (
            "the plant decided before the crash: its decision and at most the profile re-evaluation"
        )
        assert len([d for d in decided_after if d.plant_id == sansevieria]) <= 2
        (evaluation,) = await runs(h, "engine.evaluate", DAY)
        assert evaluation.outcome.value == "ok"  # the run the crash left running was taken up again
        repeated = [r for r in h.claude.requests[mark:] if r.route == "daily_decision"]
        assert len([r for r in repeated if "Monstera</data>" in str(r.body["messages"])]) <= 1, (
            "plants decided before the crash are asked again only by their profile re-evaluation"
        )
        assert 1 <= len(repeated) <= 3, (
            "the sansevieria's morning call, and at most one re-evaluation per plant"
        )
        planned = await nudges(h, NudgeKind.care_message, DAY)
        assert len(planned) == 1 and planned[0].state.value == "planned"
        assert all(planned[0].created_at >= d.made_at for d in decided_after)
        assert await h.care_message_pages(h.alex, DAY) == []  # nothing sent before 08:00
        await h.advance_to(h.local(DAY, 8, 0))
        for member in (h.alex, h.anna):
            assert await h.care_message_pages(member, DAY)
        await show_traffic(h, "p_crash")


async def test_a_time_that_does_not_exist_or_occurs_twice_runs_once(e2e_factory: Factory) -> None:
    start = datetime(2026, 3, 28, 12, 0, tzinfo=UTC)
    async with world(e2e_factory, ["monstera"], start=start) as h:
        monstera = pid(h, "monstera")
        await update_settings(h, evaluation_time=time(2, 30))
        spring = date(2026, 3, 29)  # 02:30 does not exist: 02:00 became 03:00
        await h.advance_to(h.local(spring, 5, 0), exact=True)
        found = await runs(h, "engine.evaluate", spring)
        assert len(found) == 1
        assert found[0].scheduled_for.replace(tzinfo=UTC) == datetime(
            2026, 3, 29, 1, 0, tzinfo=UTC
        )  # 03:00 CEST
        assert found[0].outcome.value == "ok" and found[0].started_at.replace(tzinfo=UTC) >= found[
            0
        ].scheduled_for.replace(tzinfo=UTC)
        # the plant was evaluated that day, at 03:00 CEST or later and on the same local day
        (decision,) = [d for d in await decisions(h, monstera, spring) if d.superseded_at is None]
        assert (
            datetime(2026, 3, 29, 1, 0, tzinfo=UTC)
            <= decision.made_at.replace(tzinfo=UTC)
            < h.local(spring + timedelta(days=1)).astimezone(UTC)
        )
        await h.advance_to(h.local(date(2026, 10, 24), 12, 0), exact=False)
        autumn = date(2026, 10, 25)  # 02:30 happens twice: 00:30 UTC (CEST) and 01:30 UTC (CET)
        # new care just after the first 02:30 gives the plant a decision on that day: it is made once
        await h.advance_to(datetime(2026, 10, 25, 0, 45, tzinfo=UTC), exact=True)
        await water(h, h.alex, "monstera")
        # the job runs 30 minutes after its time when the job it follows has not run: tick just after that
        await h.advance_to(datetime(2026, 10, 25, 1, 5, tzinfo=UTC), exact=True)
        found = await runs(h, "engine.evaluate", autumn)
        assert len(found) == 1
        assert found[0].scheduled_for.replace(tzinfo=UTC) == datetime(
            2026, 10, 25, 0, 30, tzinfo=UTC
        )
        assert found[0].outcome.value == "ok"
        assert found[0].started_at.replace(tzinfo=UTC) < datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
        (decision,) = [d for d in await decisions(h, monstera, autumn) if d.superseded_at is None]
        assert (
            datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
            <= decision.made_at.replace(tzinfo=UTC)
            < datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
        )
        await h.advance_to(h.local(autumn, 5, 0), exact=True)  # through the repeated 02:30
        assert len(await runs(h, "engine.evaluate", autumn)) == 1
        # the second 02:30 (01:30 UTC) added no run for the date: the key is the local date
        every = await h.query(select(JobRunRow).where(JobRunRow.job == "engine.evaluate"))
        assert [r.run_key for r in every if r.run_key.endswith("2026-10-25")] == [
            "engine.evaluate:2026-10-25"
        ]
        await show_traffic(h, "p_dst")
