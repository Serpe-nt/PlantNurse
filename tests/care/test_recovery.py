"""Recovery episodes: rescue, staged plans, repot rule, upgrades, stall, weekly photo (section 6)."""

from __future__ import annotations

import io
from datetime import date, timedelta

import pytest
from PIL import Image

from plantnurse.care.handlers import Handlers
from plantnurse.care.wording import REPOT_HELD
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import UpgradeSuggestion
from plantnurse.domain.enums import (
    ComparisonOutcome,
    DiagnosisAction,
    Drainage,
    IssueKey,
    ObservationKind,
    PhotoSource,
    PlanKind,
    PlantStatus,
    PositiveSign,
    RescueState,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.events import UpgradeSuggestedEvent
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.domain.services import CompletionInput, DiagnosisActionItem, Photos, UndoTarget
from tests.care.conftest import DAY, CareWorld
from tests.care.stubs import plan_of

A = DiagnosisAction
MAY = date(2027, 5, 3)


async def jobs(w: CareWorld) -> None:
    """The two jobs that act on episodes, after the outbox has settled."""
    h = Handlers(w.advisor)
    await w.drain()
    await h.job_daily(w.clock.now())
    await h.job_ai_requests(w.clock.now())
    await w.drain()


async def open_of(w: CareWorld, pid: PlantId, kind: TaskKind) -> list:  # type: ignore[type-arg]
    return [o for o in await w.tasks.open_for_plant(pid) if o.kind is kind]


def stages(*days: int):  # type: ignore[no-untyped-def]
    return plan_of(*[(d, A.observe, f"Check on day {d}", ObservationKind.better) for d in days])


# -- rescue -----------------------------------------------------------------------------------


async def test_critical_asks_for_exactly_one_rescue_plan_per_episode(world: CareWorld) -> None:
    w = world
    w.ai.rescue_script = stages(0, 3, 7)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    await jobs(w)
    assert len(w.ai.rescue_calls) == 1
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.rescue is RescueState.received
    assert w.ai.rescue_calls[0][1] == episode.episode_id
    # stressed and back to critical in the same episode: no second request
    await w.set_status(pid, PlantStatus.stressed)
    await w.set_status(pid, PlantStatus.critical)
    await jobs(w)
    assert len(w.ai.rescue_calls) == 1
    # healthy ends the episode; the next decline is a new one
    await w.set_status(pid, PlantStatus.stressed)
    await w.set_status(pid, PlantStatus.healthy)
    await w.drain()
    assert await w.advisor.recovery_episode(pid) is None
    await w.set_status(pid, PlantStatus.stressed)
    await w.set_status(pid, PlantStatus.critical)
    await jobs(w)
    assert len(w.ai.rescue_calls) == 2


async def test_a_rescue_that_is_unavailable_is_retried_by_the_daily_job_up_to_three_times(
    world: CareWorld,
) -> None:
    w = world
    w.ai.rescue_script = stages(0)
    w.ai.unavailable = True
    pid = await w.plant(status=PlantStatus.critical)
    for _ in range(5):
        await jobs(w)
    assert len(w.ai.rescue_calls) == 3
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.rescue is RescueState.unavailable


async def test_a_refused_rescue_is_unavailable_too_and_a_refused_opinion_is_asked_again(
    world: CareWorld,
) -> None:
    w = world
    w.ai.refuses = True  # the model answered, with "unavailable": nothing is raised
    pid = await w.plant(status=PlantStatus.critical)
    for _ in range(5):
        await jobs(w)
    assert len(w.ai.rescue_calls) == 3  # retried by the daily job, three attempts in all
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.rescue is RescueState.unavailable
    assert await open_of(w, pid, TaskKind.rescue_checkpoint) == []
    w.ai.refuses = False
    w.ai.rescue_script = stages(0)
    w.set_today(MAY)  # a stall, with the opinion refused: no request is recorded
    w.ai.refuses = True
    await w.set_status(pid, PlantStatus.stressed)
    await jobs(w)
    w.set_today(MAY + 60 * DAY)
    await jobs(w)
    again = await w.advisor.recovery_episode(pid)
    assert w.ai.opinion_calls and again is not None and again.second_opinion_requested_at is None


async def test_a_rescue_plan_becomes_dated_checkpoints_and_a_replacement_supersedes_them(
    world: CareWorld,
) -> None:
    w = world
    w.ai.rescue_script = stages(0, 3, 7)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    first = await open_of(w, pid, TaskKind.rescue_checkpoint)
    start = w.today
    assert [o.due_on for o in first] == [start, start + 3 * DAY, start + 7 * DAY]
    assert all(
        o.origin.value == "rescue_checkpoint" and o.observation is ObservationKind.better
        for o in first
    )
    view = await w.advisor.current_plan(pid)
    assert view is not None and [s.day_offset for s in view.steps] == [0, 3, 7]
    assert [s.occurrence_id for s in view.steps] == [o.id for o in first]
    again = await w.advisor.current_plan(pid)
    assert again == view
    await jobs(w)  # the same plan again creates nothing new
    assert [o.id for o in await open_of(w, pid, TaskKind.rescue_checkpoint)] == [
        o.id for o in first
    ]
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None
    await w.health.record_plan(
        SYSTEM, pid, PlanKind.rescue, stages(2, 9), protocol_id=episode.episode_id
    )
    await w.drain()
    assert {(await w.tasks.get(o.id)).state for o in first} == {TaskState.superseded}
    assert [o.due_on for o in await open_of(w, pid, TaskKind.rescue_checkpoint)] == [
        start + 2 * DAY,
        start + 9 * DAY,
    ]


async def test_a_stressed_diagnosis_with_two_typed_actions_makes_fixes_and_two_checkpoints(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await w.drain()
    await w.diagnose(
        pid,
        issue_key=IssueKey.low_light,
        actions=(
            DiagnosisActionItem(action=A.prune, wording="Cut the brown leaves."),
            DiagnosisActionItem(action=A.adjust_humidity, wording="Mist twice a week."),
            DiagnosisActionItem(
                action=A.water, wording="Water it."
            ),  # no occurrence: care owns watering
        ),
    )
    await w.drain()
    found = sorted(
        await open_of(w, pid, TaskKind.rescue_checkpoint), key=lambda o: (o.due_on, o.id)
    )
    today = w.today
    assert [(o.due_on, (o.payload or {})["action"]) for o in found] == [
        (today, "prune"),
        (today, "adjust_humidity"),
        (today + 7 * DAY, "observe"),
        (today + 14 * DAY, "observe"),
    ]
    assert [o.observation for o in found] == [
        None,
        None,
        ObservationKind.new_growth,
        ObservationKind.new_growth,
    ]


async def test_a_healthy_plant_with_a_diagnosis_gets_no_plan_occurrences(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await w.diagnose(
        pid,
        issue_key=IssueKey.other,
        actions=(DiagnosisActionItem(action=A.prune, wording="Cut."),),
    )
    await w.drain()
    assert await open_of(w, pid, TaskKind.rescue_checkpoint) == []


# -- the repot rule ---------------------------------------------------------------------------


async def repot_step(w: CareWorld, pid: PlantId, issue: IssueKey):  # type: ignore[no-untyped-def]
    await w.advisor.evaluate_risks(pid)
    await w.diagnose(
        pid, issue_key=issue, actions=(DiagnosisActionItem(action=A.repot, wording="Repot it."),)
    )
    await w.drain()
    view = await w.advisor.current_plan(pid)
    assert view is not None
    return next(s for s in view.steps if s.action is A.repot)


async def test_repot_is_kept_for_root_rot_no_drainage_and_a_pot_far_too_large(
    world: CareWorld,
) -> None:
    w = world
    rot = await w.plant(status=PlantStatus.stressed)
    await w.health.record_symptom(w.admin, rot, SymptomKind.soft_stem)
    assert not (await repot_step(w, rot, IssueKey.overwatering_or_root_rot)).held
    bare = await w.plant(status=PlantStatus.stressed, drainage=Drainage.no)
    assert not (await repot_step(w, bare, IssueKey.other)).held
    big = await w.plant(status=PlantStatus.stressed, pot_diameter_cm=30, canopy_width_m=0.12)
    assert not (await repot_step(w, big, IssueKey.other)).held
    bound = await w.plant(status=PlantStatus.stressed)
    assert not (await repot_step(w, bound, IssueKey.root_bound)).held
    assert (
        len(
            [
                o
                for o in await open_of(w, big, TaskKind.rescue_checkpoint)
                if (o.payload or {})["action"] == "repot"
            ]
        )
        == 1
    )


async def test_repot_is_held_with_a_reason_otherwise(world: CareWorld) -> None:
    w = world
    for issue in (IssueKey.other, IssueKey.overwatering_or_root_rot, IssueKey.low_light):
        pid = await w.plant(status=PlantStatus.stressed)
        step = await repot_step(w, pid, issue)
        assert step.held and step.held_reason == REPOT_HELD and step.wording == REPOT_HELD
        assert step.occurrence_id is None
        assert [
            o
            for o in await open_of(w, pid, TaskKind.rescue_checkpoint)
            if (o.payload or {})["action"] == "repot"
        ] == []


# -- upgrades ---------------------------------------------------------------------------------


async def test_growth_and_two_clean_weeks_suggest_one_level_up_never_to_healthy(
    world: CareWorld,
) -> None:
    w = world
    w.ai.rescue_script = stages(0)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=9)
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None  # not 14 clean days yet
    w.advance(days=5)
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None
    assert (suggestion.from_status, suggestion.to_status) == (
        PlantStatus.critical,
        PlantStatus.stressed,
    )
    assert suggestion.positive_sign is PositiveSign.growth and suggestion.key == "upgrade.stressed"
    assert suggestion.text.startswith("New growth on ") and "14 days" in suggestion.text
    assert await w.advisor.upgrade_suggestion(pid) == suggestion  # no symptom since: kept
    await w.drain()
    # from stressed the next suggestion points to healthy
    await w.set_status(pid, PlantStatus.stressed)
    await w.drain()
    assert await w.advisor.upgrade_suggestion(pid) is None


async def test_a_symptom_on_day_ten_prevents_the_suggestion(world: CareWorld) -> None:
    w = world
    w.ai.rescue_script = stages(0)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=9)
    await w.health.record_symptom(w.admin, pid, SymptomKind.drooping)
    w.advance(days=5)  # 15 days after the start, 5 after the symptom
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None


async def suggested_critical(w: CareWorld) -> tuple[PlantId, UpgradeSuggestion]:
    pid = await critical_plant(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=15)
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None
    return pid, suggestion


async def test_a_symptom_after_the_suggestion_withdraws_it_even_before_the_daily_run(
    world: CareWorld,
) -> None:
    w = world
    pid, _ = await suggested_critical(w)
    w.advance(hours=3)
    symptom = await w.health.record_symptom(w.admin, pid, SymptomKind.drooping)
    assert await w.advisor.upgrade_suggestion(pid) is None  # no job ran in between
    await w.health.close_symptom(w.admin, symptom.id)
    assert await w.advisor.upgrade_suggestion(pid) is None  # a closed symptom was still observed
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None


async def test_a_symptom_recorded_after_the_suggestion_withdraws_it_though_observed_before(
    world: CareWorld,
) -> None:
    w = world
    pid, first = await suggested_critical(w)
    w.advance(days=1)
    await w.health.record_symptom(
        w.admin, pid, SymptomKind.drooping, observed_at=first.suggested_at - timedelta(days=3)
    )
    assert await w.advisor.upgrade_suggestion(pid) is None  # observed before, recorded after
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None


@pytest.mark.parametrize(
    ("kind", "origin"),
    [
        (TaskKind.rescue_checkpoint, TaskOrigin.rescue_checkpoint),
        (TaskKind.follow_up, TaskOrigin.diagnosis_follow_up),
    ],
)
async def test_a_worse_answer_after_the_suggestion_withdraws_it(
    world: CareWorld, kind: TaskKind, origin: TaskOrigin
) -> None:
    w = world
    pid, first = await suggested_critical(w)
    w.advance(hours=3)
    await check_in(w, pid, ObservationKind.better, kind, origin)
    assert await w.advisor.upgrade_suggestion(pid) == first  # a better answer changes nothing
    w.advance(hours=1)  # the check-in key holds the time: a new answer is a new occurrence
    await check_in(w, pid, ObservationKind.worse, kind, origin)
    assert await w.advisor.upgrade_suggestion(pid) is None


async def test_a_withdrawn_suggestion_is_made_again_after_a_new_sign_and_a_new_clean_period(
    world: CareWorld,
) -> None:
    w = world
    seen: list[UpgradeSuggestedEvent] = []

    async def collect(event: UpgradeSuggestedEvent) -> None:
        seen.append(event)

    w.container.events.subscribe(UpgradeSuggestedEvent, "test.upgrades", collect)
    pid, first = await suggested_critical(w)
    w.advance(hours=3)
    await w.health.record_symptom(w.admin, pid, SymptomKind.drooping)
    at = w.clock.now()
    await jobs(w)
    w.advance(hours=1)
    await w.health.record_growth(w.admin, pid)
    w.clock.set(at + timedelta(days=14, minutes=-1))
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None  # the clean period is not over
    w.clock.set(at + timedelta(days=14))
    await jobs(w)
    again = await w.advisor.upgrade_suggestion(pid)
    assert again is not None and again.suggested_at == w.clock.now() > first.suggested_at
    assert again.positive_sign_at > at and again.to_status is PlantStatus.stressed
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) == again  # kept again, exactly one
    assert len(seen) == 2  # one event per suggestion made


async def test_without_a_new_sign_a_withdrawn_suggestion_is_not_made_again(
    world: CareWorld,
) -> None:
    w = world
    pid, _ = await suggested_critical(w)
    w.advance(hours=3)
    await check_in(w, pid, ObservationKind.worse)
    w.advance(days=30)  # a long clean stretch, but no positive sign after the worse answer
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None


async def check_in(
    w: CareWorld,
    pid: PlantId,
    answer: ObservationKind,
    kind: TaskKind = TaskKind.rescue_checkpoint,
    origin: TaskOrigin = TaskOrigin.rescue_checkpoint,
) -> None:
    """Make a check-in of the kind due today and answer it now."""
    made = await w.advisor.d.occurrence(
        pid, kind, origin, w.today, f"checkin:{kind}:{w.clock.now().isoformat()}",
        observation=ObservationKind.better,
    )  # fmt: skip
    await w.tasks.complete(
        w.admin,
        made.id,
        0,
        CompletionInput(response=TaskResponse.observed, observation=answer),
        operation_id=f"checkin-{made.id}",
    )


async def critical_plant(w: CareWorld) -> PlantId:
    w.ai.rescue_script = stages(0)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    return pid


async def test_a_worse_answer_after_the_growth_blocks_the_suggestion(world: CareWorld) -> None:
    w = world
    pid = await critical_plant(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=1)
    await check_in(w, pid, ObservationKind.worse)
    w.advance(days=18)  # long past 14 days from either, but no sign followed the worse answer
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None


async def test_growth_soon_after_a_worse_answer_waits_for_fourteen_clean_days_from_it(
    world: CareWorld,
) -> None:
    w = world
    pid = await critical_plant(w)
    w.advance(days=2)
    await check_in(w, pid, ObservationKind.worse)
    w.advance(days=6)
    await w.health.record_growth(
        w.admin, pid
    )  # eight days after the start, six after the worse answer
    w.advance(days=7)  # 13 days after the worse answer
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is None
    w.advance(days=2)  # 15 days after it
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None and suggestion.positive_sign is PositiveSign.growth
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) == suggestion  # exactly one


async def test_growth_after_a_worse_answer_and_fourteen_clean_days_suggest_once(
    world: CareWorld,
) -> None:
    w = world
    pid = await critical_plant(w)
    w.advance(days=2)
    await check_in(
        w, pid, ObservationKind.worse, TaskKind.follow_up, TaskOrigin.diagnosis_follow_up
    )
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=15)
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None and suggestion.to_status is PlantStatus.stressed
    assert suggestion.positive_sign is PositiveSign.growth


@pytest.mark.parametrize("answer", [ObservationKind.same, ObservationKind.better])
async def test_same_and_better_answers_do_not_block_the_suggestion(
    world: CareWorld, answer: ObservationKind
) -> None:
    w = world
    pid = await critical_plant(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=1)
    await check_in(w, pid, answer)
    w.advance(days=15)
    await jobs(w)
    assert await w.advisor.upgrade_suggestion(pid) is not None


@pytest.mark.parametrize("source", ["symptom", "worse_answer"])
async def test_a_source_exactly_fourteen_days_old_no_longer_blocks_the_suggestion(
    world: CareWorld, source: str
) -> None:
    w = world
    pid = await critical_plant(w)
    w.advance(days=2)
    at = w.clock.now()
    if source == "symptom":
        await w.health.record_symptom(w.admin, pid, SymptomKind.drooping)
    else:
        await check_in(w, pid, ObservationKind.worse)
    w.advance(hours=1)
    await w.health.record_growth(w.admin, pid)  # a sign after the source
    w.clock.set(at + timedelta(days=14, minutes=-1))
    await jobs(w)
    assert (
        await w.advisor.upgrade_suggestion(pid) is None
    )  # 13 days 23 h 59 min: still in the last 14 days
    w.clock.set(at + timedelta(days=14))
    await jobs(w)
    assert (
        await w.advisor.upgrade_suggestion(pid) is not None
    )  # exactly 14 days: not "in the last 14 days"


async def test_a_worse_answer_from_before_the_episode_is_ignored(world: CareWorld) -> None:
    w = world
    pid = await w.plant()  # healthy: no episode yet
    await check_in(w, pid, ObservationKind.worse)
    w.advance(days=1)
    await w.set_status(pid, PlantStatus.stressed)  # the episode starts a day after the answer
    await jobs(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=15)
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None and suggestion.to_status is PlantStatus.healthy


async def test_a_worse_answer_from_before_a_restored_plants_new_episode_is_ignored(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    w.advance(days=10)
    await check_in(w, pid, ObservationKind.worse)
    w.advance(days=1)
    await w.inventory.archive(w.admin, pid)
    await w.drain()
    w.advance(days=1)
    await w.inventory.restore(
        w.admin, pid
    )  # a new episode starts, though the last status change is old
    await jobs(w)
    w.advance(days=1)
    await w.health.record_growth(w.admin, pid)
    w.advance(days=9)  # 12 days after the worse answer, which the new episode does not see
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None and suggestion.to_status is PlantStatus.healthy


async def test_an_observed_answer_is_possible_only_on_check_ins(world: CareWorld) -> None:
    w = world
    pid = await critical_plant(w)
    other = await w.advisor.d.occurrence(
        pid, TaskKind.repot_check, TaskOrigin.recurrence, w.today, "not-a-check-in"
    )
    with pytest.raises(
        ValidationFailed
    ):  # so no other kind can carry a "worse" for the upgrade rule
        await w.tasks.complete(
            w.admin,
            other.id,
            0,
            CompletionInput(response=TaskResponse.observed, observation=ObservationKind.worse),
            operation_id="not-a-check-in",
        )


async def test_a_better_photo_comparison_counts_as_a_positive_sign(world: CareWorld) -> None:
    w = world
    w.ai.rescue_script = stages(0)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    photos = w.container.get(Photos)

    async def photo(name: str) -> AttachmentId:
        buffer = io.BytesIO()
        Image.new("RGB", (64, 64), name).save(buffer, "PNG")
        added = await photos.add(
            w.admin, pid, buffer.getvalue(), source=PhotoSource.timeline, operation_id=f"p-{name}"
        )
        return AttachmentId(added.id)

    before, after = await photo("green"), await photo("red")
    w.advance(days=1)
    await w.health.record_photo_comparison(
        SYSTEM, pid, before, after, ComparisonOutcome.better, "Fuller."
    )
    w.advance(days=15)
    await jobs(w)
    suggestion = await w.advisor.upgrade_suggestion(pid)
    assert suggestion is not None and suggestion.positive_sign is PositiveSign.photo_better
    assert suggestion.text.startswith("A better photo on ")


async def test_voiding_the_growth_entry_removes_its_effect(world: CareWorld) -> None:
    w = world
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    w.advance(days=1)
    entry = await w.health.record_growth(w.admin, pid)
    with_growth = await w.advisor.recovery_episode(pid)
    await w.care.void(w.admin, UndoTarget(kind="growth", id=entry.id))
    without = await w.advisor.recovery_episode(pid)
    assert with_growth is not None and without is not None
    clock_with, clock_without = with_growth.stall_clock_from, without.stall_clock_from
    assert clock_with > clock_without


# -- stall ------------------------------------------------------------------------------------


async def test_four_weeks_without_progress_in_the_growing_season_asks_one_second_opinion(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(MAY)
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.stall_due_on == MAY + 28 * DAY
    w.set_today(MAY + timedelta(days=27))
    await jobs(w)
    assert w.ai.opinion_calls == []
    w.set_today(MAY + timedelta(days=28))
    await jobs(w)
    await jobs(w)
    assert [reason.value for _, reason in w.ai.opinion_calls] == ["stalled_recovery"]
    w.set_today(MAY + timedelta(days=60))
    await jobs(w)
    assert len(w.ai.opinion_calls) == 1  # one per stall: the clock restarted when it was asked
    again = await w.advisor.recovery_episode(pid)
    assert again is not None and again.second_opinion_requested_at is not None


async def test_in_a_dark_month_the_stall_takes_eight_weeks(world: CareWorld) -> None:
    w = world
    w.set_today(date(2026, 12, 1))
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    for days in (28, 40, 55):
        w.set_today(date(2026, 12, 1) + timedelta(days=days))
        await jobs(w)
        assert w.ai.opinion_calls == [], days
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.stall_due_on == date(2026, 12, 1) + 56 * DAY
    w.set_today(date(2026, 12, 1) + timedelta(days=56))
    await jobs(w)
    assert len(w.ai.opinion_calls) == 1


@pytest.mark.parametrize(
    ("start", "due_after"),
    [
        (date(2027, 9, 25), 56),  # light month now, but the four weeks end on 23 October: dark
        (date(2027, 3, 25), 28),  # dark month now, but the four weeks end on 22 April: light
        (date(2027, 9, 1), 28),
    ],
)
async def test_the_stall_is_longer_when_the_day_it_would_end_is_in_a_dark_month(
    world: CareWorld, start: date, due_after: int
) -> None:
    w = world
    w.set_today(start)
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.stall_due_on == start + due_after * DAY
    w.set_today(start + timedelta(days=due_after - 1))
    await jobs(w)
    assert w.ai.opinion_calls == []
    w.set_today(start + timedelta(days=due_after))
    await jobs(w)
    assert len(w.ai.opinion_calls) == 1


async def test_a_better_checkpoint_answer_restarts_the_stall_clock_but_same_does_not(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(MAY)
    pid = await w.plant(status=PlantStatus.stressed)
    await w.drain()
    await w.diagnose(pid, issue_key=IssueKey.other)
    await w.drain()
    week1, week2 = sorted(await open_of(w, pid, TaskKind.rescue_checkpoint), key=lambda o: o.due_on)
    w.set_today(MAY + timedelta(days=8))
    await w.tasks.complete(
        w.admin,
        week1.id,
        0,
        CompletionInput(response=TaskResponse.observed, observation=ObservationKind.better),
        operation_id="week1",
    )
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.stall_due_on == MAY + (8 + 28) * DAY
    w.set_today(MAY + timedelta(days=15))
    await w.tasks.complete(
        w.admin,
        week2.id,
        0,
        CompletionInput(response=TaskResponse.observed, observation=ObservationKind.same),
        operation_id="week2",
    )
    again = await w.advisor.recovery_episode(pid)
    assert again is not None and again.stall_due_on == MAY + (8 + 28) * DAY
    w.set_today(MAY + timedelta(days=28))  # the original four weeks pass: nothing is asked
    await jobs(w)
    assert w.ai.opinion_calls == []
    w.set_today(MAY + timedelta(days=36))
    await jobs(w)
    assert len(w.ai.opinion_calls) == 1


async def test_a_symptom_gone_answer_restarts_the_stall_clock(world: CareWorld) -> None:
    w = world
    w.set_today(MAY)
    pid = await w.plant(status=PlantStatus.stressed)
    await w.health.record_symptom(w.admin, pid, SymptomKind.drooping)
    await w.diagnose(pid, issue_key=IssueKey.other)
    await w.drain()
    week1 = min(await open_of(w, pid, TaskKind.rescue_checkpoint), key=lambda o: o.due_on)
    w.set_today(MAY + timedelta(days=8))
    await w.tasks.complete(
        w.admin,
        week1.id,
        0,
        CompletionInput(response=TaskResponse.observed, observation=ObservationKind.symptom_gone),
        operation_id="gone",
    )
    episode = await w.advisor.recovery_episode(pid)
    assert episode is not None and episode.stall_due_on == MAY + (8 + 28) * DAY
    w.set_today(MAY + timedelta(days=28))  # the original four weeks pass: nothing is asked
    await jobs(w)
    assert w.ai.opinion_calls == []
    w.set_today(MAY + timedelta(days=36))
    await jobs(w)
    assert len(w.ai.opinion_calls) == 1


async def test_a_growth_entry_at_week_three_restarts_the_clock(world: CareWorld) -> None:
    w = world
    w.set_today(MAY)
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    w.set_today(MAY + timedelta(days=21))
    await w.health.record_growth(w.admin, pid)
    w.set_today(MAY + timedelta(days=28))
    await jobs(w)
    assert w.ai.opinion_calls == []
    w.set_today(MAY + timedelta(days=49))
    await jobs(w)
    assert len(w.ai.opinion_calls) == 1


# -- weekly photo -----------------------------------------------------------------------------


async def photo_dues(w: CareWorld, pid: PlantId, start: date, days: int) -> list[date]:
    """Run the daily jobs on each of the days after start; the due days of every photo request seen."""
    due: set[date] = set()
    for offset in range(1, days + 1):
        w.set_today(start + timedelta(days=offset))
        await jobs(w)
        due |= {o.due_on for o in await open_of(w, pid, TaskKind.photo_request)}
    return sorted(due)


async def test_a_photo_is_asked_every_fourteen_days_while_stressed_and_never_once_healthy(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(MAY)
    pid = await w.plant(status=PlantStatus.stressed)
    await jobs(w)
    assert await open_of(w, pid, TaskKind.photo_request) == []
    assert await photo_dues(w, pid, MAY, 30) == [MAY + 14 * DAY, MAY + 28 * DAY]
    photos = await open_of(w, pid, TaskKind.photo_request)
    assert all((o.payload or {})["view_type"] == "whole_plant" for o in photos)
    assert all(
        (o.payload or {})["text"] == "Progress photo, same angle as last time." for o in photos
    )
    await w.set_status(pid, PlantStatus.healthy)
    await w.drain()
    assert await open_of(w, pid, TaskKind.photo_request) == []
    w.set_today(MAY + timedelta(days=40))
    await jobs(w)
    assert await open_of(w, pid, TaskKind.photo_request) == []


async def test_a_critical_plant_is_asked_every_seven_days(world: CareWorld) -> None:
    w = world
    w.set_today(MAY)
    w.ai.refuses = True  # no rescue plan: only the photo cadence is under test
    pid = await w.plant(status=PlantStatus.critical)
    assert await photo_dues(w, pid, MAY, 22) == [MAY + n * 7 * DAY for n in (1, 2, 3)]


async def test_the_next_photo_follows_the_status_on_the_day_it_is_created(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(MAY)
    w.ai.refuses = True  # no rescue plan: only the photo cadence is under test
    pid = await w.plant(status=PlantStatus.stressed)
    assert await photo_dues(w, pid, MAY, 14) == [MAY + 14 * DAY]
    await w.set_status(pid, PlantStatus.critical)  # worse after the first photo: weekly from here
    assert await photo_dues(w, pid, MAY + 14 * DAY, 16) == [
        MAY + 14 * DAY,
        MAY + 21 * DAY,
        MAY + 28 * DAY,
    ]
    await w.set_status(pid, PlantStatus.stressed)  # and better again: two weeks after the last one
    assert await photo_dues(w, pid, MAY + 30 * DAY, 20) == [
        MAY + 14 * DAY,
        MAY + 21 * DAY,
        MAY + 28 * DAY,
        MAY + 42 * DAY,
    ]
