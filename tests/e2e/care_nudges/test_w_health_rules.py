"""Scenario W: health rules (C16-C20, C23)."""

from __future__ import annotations

import html
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

import pytest

from plantnurse.bot.insights.callbacks import UpgradeCb
from plantnurse.bot.insights.constants import UPGRADE_CHANGED
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    DecisionAction,
    DiagnosisAction,
    IssueKey,
    NudgeKind,
    ObservationKind,
    PlanKind,
    PlantStatus,
    PositiveSign,
    ReadingLevel,
    RescueState,
    StandingRiskKind,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.errors import Refused
from plantnurse.domain.ids import MemberId, OccurrenceId
from plantnurse.domain.nudges import CareMessageContent
from plantnurse.domain.services import DiagnosisContent, FollowUpSpec, PlanStage, StagedPlan
from tests.e2e.care_nudges.helpers_2 import (
    jump_to,
    nudges,
    open_items,
    pid,
    read,
    seed_healthy,
    show_traffic,
    timeline,
    water,
    world,
)
from tests.e2e.harness import Harness, Member
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import (
    diagnosis_content,
    rescue_output,
    second_opinion_output,
    staged_plan,
)

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
JAN1, JAN2 = date(2027, 1, 1), date(2027, 1, 2)


async def member_id(h: Harness, member: Member) -> MemberId:
    return MemberId(h.ids[member.key])


async def set_status(h: Harness, key: str, status: PlantStatus) -> None:
    await h.services.health.set_status(
        await h.admin_actor(), pid(h, key), status, reason="arranged", source=StatusSource.admin
    )
    await h.settle()


async def day(h: Harness, when: date) -> None:
    """The household's morning of that day: the jobs of the day have run by 07:00."""
    await jump_to(h, h.local(when, 5, 59))
    await h.advance_to(h.local(when, 7, 0))


async def test_one_rescue_plan_per_episode_and_a_staged_plan_for_the_stressed_fern(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["calathea", "fern"]) as h:
        advisor = h.container.get(CareAdvisor)
        calathea, fern = pid(h, "calathea"), pid(h, "fern")
        h.ai.script("rescue_plan", ok(rescue_output()), repeat=True)
        h.ai.available()
        await h.advance_by(timedelta(hours=2))
        assert h.ai.calls("rescue_plan") == 1, "the critical calathea asked for one plan"
        episode = await advisor.recovery_episode(calathea)
        assert episode is not None and episode.rescue is RescueState.received
        plan = await advisor.current_plan(calathea)
        assert plan is not None and plan.plan_kind is PlanKind.rescue
        assert [s.action.value for s in plan.steps] == ["withhold_water", "observe"]
        assert plan.steps[1].occurrence_id is not None
        stressed = await advisor.recovery_episode(fern)
        assert stressed is not None and stressed.rescue is RescueState.not_requested

        # better and critical again inside the same episode: no second plan
        await set_status(h, "calathea", PlantStatus.stressed)
        await set_status(h, "calathea", PlantStatus.critical)
        await h.advance_by(timedelta(hours=2))
        assert h.ai.calls("rescue_plan") == 1

        # the stressed fern gets the staged plan of its diagnosis, not a rescue plan
        content = diagnosis_content().model_copy(update={"staged_plan": staged_plan()})
        await h.services.health.record_diagnosis(SYSTEM, fern, content, analysis_id=None)
        await h.settle()
        view = await advisor.current_plan(fern)
        assert view is not None and view.plan_kind is PlanKind.staged
        assert [s.action.value for s in view.steps] == ["withhold_water", "observe"]
        checkpoint = await h.services.tasks.get(view.steps[1].occurrence_id)
        assert checkpoint.kind is TaskKind.rescue_checkpoint
        assert checkpoint.origin is TaskOrigin.rescue_checkpoint
        assert h.ai.calls("rescue_plan") == 1

        # healthy ends the episode; the next decline is a new one with its own plan
        await set_status(h, "calathea", PlantStatus.stressed)
        await set_status(h, "calathea", PlantStatus.healthy)
        assert await advisor.recovery_episode(calathea) is None
        await set_status(h, "calathea", PlantStatus.critical)
        await h.advance_by(timedelta(hours=2))
        assert h.ai.calls("rescue_plan") == 2
        await show_traffic(h, "w_rescue")


async def test_an_upgrade_needs_evidence_and_two_clean_weeks_and_check_first_stays(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["calathea", "fern", "monstera"]) as h:
        advisor = h.container.get(CareAdvisor)
        engine = h.container.get(Engine)
        fern, monstera = pid(h, "fern"), pid(h, "monstera")
        for key in ("fern", "monstera"):  # past calibration, due since Tue 1 Dec
            await seed_healthy(h, key)
        await h.advance_by(timedelta(hours=1))
        admin = await h.admin_actor()

        # no evidence: no suggestion, one level at a time, and an old button changes nothing
        await day(h, date(2026, 12, 16))
        assert await advisor.upgrade_suggestion(fern) is None
        with pytest.raises(Refused) as skipped:
            await h.services.health.set_status(
                admin,
                pid(h, "calathea"),
                PlantStatus.healthy,
                reason="x",
                source=StatusSource.admin,
            )
        assert skipped.value.code == "one_level_at_a_time"
        await h.alex.send_text("/start")
        home = h.alex.screen()
        await h.alex.tap_data(home, UpgradeCb(plant_id=fern, to=PlantStatus.healthy).pack())
        assert (await h.services.inventory.plant(fern)).status is PlantStatus.stressed
        assert UPGRADE_CHANGED in h.alex.text_of(h.alex.current(home))

        # growth, then a new symptom, then growth again: the two weeks count from the symptom
        await h.services.health.record_growth(admin, fern)
        await h.services.health.record_symptom(admin, fern, SymptomKind.drooping)
        await day(h, date(2026, 12, 22))
        assert await advisor.upgrade_suggestion(fern) is None, "the growth came before the symptom"
        await h.services.health.record_growth(admin, fern)
        await day(h, date(2026, 12, 30))
        assert await advisor.upgrade_suggestion(fern) is None, "13 days after the symptom"
        await day(h, date(2026, 12, 31))
        suggestion = await advisor.upgrade_suggestion(fern)
        assert suggestion is not None and suggestion.positive_sign is PositiveSign.growth
        assert suggestion.to_status is PlantStatus.healthy
        assert (await engine.guarded_advice(fern)).action is DecisionAction.check_first
        await h.alex.tap_data(home, UpgradeCb(plant_id=fern, to=PlantStatus.healthy).pack())
        assert (await h.services.inventory.plant(fern)).status is PlantStatus.healthy
        # healthy now, overdue like the monstera that was never ill: that one is advised to water,
        # the upgraded one still checks first
        assert (await engine.guarded_advice(monstera)).action is DecisionAction.water
        assert (await engine.guarded_advice(fern)).action is DecisionAction.check_first

        # check-first lasts for one more full cycle: until two cycle-starting waterings (each after a
        # ready reading) have been logged since the upgrade (care-rules 2.6)
        await h.advance_by(
            timedelta(minutes=1)
        )  # a watering counts only if it is after the upgrade
        await read(h, h.alex, "fern", CheckKind.top_2cm, ReadingLevel.dry)
        await water(h, h.alex, "fern")
        await day(h, date(2027, 1, 8))  # due again, one watering since the upgrade
        assert (await engine.guarded_advice(fern)).action is DecisionAction.check_first
        await read(h, h.alex, "fern", CheckKind.top_2cm, ReadingLevel.dry)
        await water(h, h.alex, "fern")
        await day(h, date(2027, 1, 17))  # due again, two waterings since the upgrade
        assert (await engine.guarded_advice(fern)).action is DecisionAction.water
        await show_traffic(h, "w_upgrade")


async def test_in_december_the_second_opinion_takes_eight_weeks_and_is_asked_once(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["calathea"]) as h:
        advisor = h.container.get(CareAdvisor)
        calathea = pid(h, "calathea")
        h.ai.script("rescue_plan", ok(rescue_output()))
        h.ai.script("rescue_plan", ok(second_opinion_output()))
        h.ai.available()
        await h.advance_by(timedelta(hours=2))
        assert h.ai.calls("rescue_plan") == 1  # the rescue plan; episode started Tue 1 Dec
        episode = await advisor.recovery_episode(calathea)
        assert episode is not None and episode.stall_due_on == date(2026, 12, 1) + timedelta(
            days=56
        )
        for when in (
            date(2026, 12, 29),
            date(2027, 1, 25),
        ):  # four weeks, then the day before eight
            await day(h, when)
            assert h.ai.calls("rescue_plan") == 1, when
        await day(h, date(2027, 1, 26))
        assert h.ai.calls("rescue_plan") == 2
        asked = await advisor.recovery_episode(calathea)
        assert asked is not None and asked.second_opinion_requested_at is not None
        await day(h, date(2027, 2, 20))
        assert h.ai.calls("rescue_plan") == 2, "one second opinion per stall"
        await show_traffic(h, "w_stall_dark")


async def test_in_the_growing_season_four_weeks_without_a_sign_ask_for_one_second_opinion(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["fern"]) as h:
        advisor = h.container.get(CareAdvisor)
        fern = pid(h, "fern")
        h.ai.script("rescue_plan", ok(second_opinion_output()))
        h.ai.available()
        await set_status(h, "fern", PlantStatus.healthy)  # the winter episode ends
        await jump_to(h, h.local(date(2027, 4, 1), 12, 0))
        await set_status(h, "fern", PlantStatus.stressed)  # a new one begins on Thu 1 Apr
        episode = await advisor.recovery_episode(fern)
        assert episode is not None and episode.stall_due_on == date(2027, 4, 29)
        await day(h, date(2027, 4, 28))
        assert h.ai.calls("rescue_plan") == 0
        await day(h, date(2027, 4, 29))
        assert h.ai.calls("rescue_plan") == 1
        await day(h, date(2027, 5, 10))
        assert h.ai.calls("rescue_plan") == 1
        await show_traffic(h, "w_stall_light")


def diagnosis(issue: IssueKey, **update: object) -> DiagnosisContent:
    base = diagnosis_content(issue).model_copy(update={"follow_up": None, "staged_plan": None})
    return base.model_copy(update=update)


async def record(h: Harness, key: str, content: DiagnosisContent) -> None:
    await h.services.health.record_diagnosis(SYSTEM, pid(h, key), content, analysis_id=None)
    await h.settle()


async def test_feeding_repotting_risks_and_diagnoses_follow_the_health_rules(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["fern", "calathea", "aloe"]) as h:
        engine = h.container.get(Engine)
        advisor = h.container.get(CareAdvisor)
        fern, calathea = pid(h, "fern"), pid(h, "calathea")
        # two ready checks well before the interval is over, in two of the last three cycles
        await timeline(
            h, "fern", CareKind.water, CheckKind.top_2cm,
            [(30, "water", None), (28, "read", ReadingLevel.dry), (20, "water", None),
             (18, "read", ReadingLevel.dry), (10, "water", None)],
        )  # fmt: skip
        await day(h, date(2026, 12, 2))
        risks = {
            k: {r.kind for r in await advisor.standing_risks(pid(h, k))}
            for k in ("fern", "calathea", "aloe")
        }
        assert StandingRiskKind.dries_too_fast in risks["fern"]
        assert StandingRiskKind.no_drainage in risks["calathea"]
        assert StandingRiskKind.pot_too_large in risks["aloe"]
        assert StandingRiskKind.dries_too_fast not in risks["calathea"] | risks["aloe"]

        # feeding: held for a stressed plant; half strength for a nutrient deficiency with sound roots
        assert (await engine.guarded_advice(fern)).feed.value == "held"
        look = FollowUpSpec(
            due_in_days=7, observation=ObservationKind.better, what_to_look_for="Greener"
        )
        nutrient = diagnosis(
            IssueKey.nutrient_deficiency, nutrient_deficiency=True, roots_sound=True, follow_up=look
        )
        rotten = diagnosis(
            IssueKey.overwatering_or_root_rot,
            nutrient_deficiency=True,
            roots_sound=False,
            follow_up=look,
        )
        follow_ups: list[int] = []
        for content, feed in ((nutrient, "half"), (rotten, "held"), (nutrient, "half")):
            await record(h, "fern", content)  # (the middle one names root damage)
            assert (await engine.guarded_advice(fern)).feed.value == feed
            ids = {o.id for o in await open_items(h, "fern", TaskKind.follow_up)}
            follow_ups.append(max(ids))
        assert (
            await engine.guarded_advice(calathea)
        ).feed.value == "held"  # critical, no diagnosis

        # a new diagnosis supersedes only the follow-up with the same issue key
        first, second, third = [await h.services.tasks.get(OccurrenceId(i)) for i in follow_ups]
        assert (first.state, second.state, third.state) == (
            TaskState.superseded,
            TaskState.open,
            TaskState.open,
        )
        assert (first.issue_key, second.issue_key) == (
            IssueKey.nutrient_deficiency,
            IssueKey.overwatering_or_root_rot,
        )

        # roots not known: still half strength (only a known root problem or rot holds it back)
        unknown = diagnosis(
            IssueKey.nutrient_deficiency, nutrient_deficiency=True, roots_sound=None
        )
        await record(h, "fern", unknown)
        assert (await engine.guarded_advice(fern)).feed.value == "half"
        # rot named as the cause holds it back though nobody said the roots are unsound
        rot_only = diagnosis(
            IssueKey.overwatering_or_root_rot, nutrient_deficiency=True, roots_sound=None
        )
        await record(h, "fern", rot_only)
        assert (await engine.guarded_advice(fern)).feed.value == "held"

        # repotting: allowed for no drainage and for a pot far too large, held for the others
        await set_status(h, "aloe", PlantStatus.stressed)
        repot = diagnosis(
            IssueKey.other,
            staged_plan=StagedPlan(
                stages=(
                    PlanStage(day_offset=0, action=DiagnosisAction.repot, wording="Repot it."),
                ),
                standing_instructions="",
            ),
        )
        for key in ("calathea", "aloe", "fern"):
            await record(h, key, repot)
        for key, allowed in (("calathea", True), ("aloe", True), ("fern", False)):
            steps = [
                o for o in await open_items(h, key, TaskKind.rescue_checkpoint)
                if (o.payload or {}).get("action") == "repot"
            ]  # fmt: skip
            assert bool(steps) is allowed, key
            view = await advisor.current_plan(pid(h, key))
            assert view is not None
            (step,) = [s for s in view.steps if s.action is DiagnosisAction.repot]
            assert step.held is not allowed, key
        await show_traffic(h, "w_rules")


async def test_the_monthly_report_is_a_screen_a_badge_and_one_line_never_its_own_message(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera"]) as h:
        advisor = h.container.get(CareAdvisor)
        await jump_to(h, h.local(date(2026, 12, 31), 12, 0))
        assert await advisor.latest_report() is None and await advisor.report_ready() is None
        heard = (len(h.alex.received()), len(h.anna.received()))
        await jump_to(h, h.local(JAN1, 5, 59))
        await h.advance_to(h.local(JAN1, 8, 5))
        report = await advisor.latest_report()  # built by the monthly job at 06:30 on the 1st
        assert report is not None and report.month == "2026-12"
        assert await advisor.report_ready() is not None and await advisor.report_unseen(
            await member_id(h, h.alex)
        )
        # the care message of the 1st was planned at 06:00, before the 06:30 report: no line, no extra message
        (first,) = await nudges(h, NudgeKind.care_message, JAN1)
        assert isinstance(first.content, CareMessageContent) and first.content.report_month is None
        first_pages = {m: await h.care_message_pages(m, JAN1) for m in (h.alex, h.anna)}
        assert (len(h.alex.received()), len(h.anna.received())) == (
            heard[0] + len(first_pages[h.alex]),
            heard[1] + len(first_pages[h.anna]),
        )
        assert not [
            k for k in NudgeKind if k is not NudgeKind.care_message and await nudges(h, k, JAN1)
        ]

        # the Home badge is there at once
        await h.alex.send_text("/start")
        assert "Report ready" in h.alex.text_of(h.alex.screen())

        # one line in the next care message, whatever day it lands on (overdue items back off)
        next_day = (await h.container.get(Engine).upcoming(JAN2, 14)).next_care_day
        assert next_day is not None
        heard = (len(h.alex.received()), len(h.anna.received()))
        await jump_to(h, h.local(next_day, 5, 59))
        await h.advance_to(h.local(next_day, 8, 5))
        (message,) = await nudges(h, NudgeKind.care_message, next_day)
        content = message.content
        assert isinstance(content, CareMessageContent)
        notice_line = content.report_line
        assert content.report_month == "2026-12" and notice_line
        for member in (h.alex, h.anna):
            pages = await h.care_message_pages(member, next_day)
            assert notice_line in html.unescape(member.text_of(pages[0]))
            assert all(notice_line not in member.text_of(p) for p in pages[1:])
            assert len(member.received()) == heard[0 if member is h.alex else 1] + len(pages)
        assert await advisor.report_ready() is None, "announced when the message went out"
        assert not [
            k for k in NudgeKind if k is not NudgeKind.care_message and await nudges(h, k, next_day)
        ]

        # the badge shows until this member opens the report; the other member keeps theirs
        await h.alex.send_text("/start")
        home = h.alex.screen()
        assert "Report ready" in h.alex.text_of(home)
        await h.alex.tap(home, "Health report")
        assert report.headline in h.alex.text_of(h.alex.screen())
        await h.alex.send_text("/start")
        assert "Report ready" not in h.alex.text_of(h.alex.screen())
        await h.anna.send_text("/start")
        assert "Report ready" in h.anna.text_of(h.anna.screen())
        await show_traffic(h, "w_report")
