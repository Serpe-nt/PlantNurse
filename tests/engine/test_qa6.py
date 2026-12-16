"""QA round 6 (2026-12-16), engine: one regression test per finding."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.engine import Hold
from plantnurse.domain.enums import (
    DecisionAction,
    DecisionSource,
    GrowingMedium,
    Language,
    PlantStatus,
    ReadingMeaning,
    ReviewTrend,
    Urgency,
)
from plantnurse.domain.services import HouseholdSettings, WeeklyReview
from plantnurse.engine.estimator.model import learned_factor, observation
from plantnurse.engine.evaluation.decide import Proposal, build_decision
from plantnurse.engine.guards.advice import _next_on
from plantnurse.engine.guards.rules import WaterInputs, water_verdict
from plantnurse.engine.nudge_planning.times import Rules
from tests.engine.conftest import EngineWorld
from tests.engine.support import past_calibration

START = datetime(2026, 12, 1, tzinfo=UTC)


def _cycle(*readings: tuple[int, ReadingMeaning]) -> NS:
    return NS(
        watering=NS(happened_at=START),
        readings=tuple(NS(happened_at=START + timedelta(days=d), meaning=m) for d, m in readings),
    )


def test_estimator_1_a_veto_reading_is_not_a_not_ready_observation() -> None:
    veto = _cycle((9, ReadingMeaning.veto))
    assert observation(veto, 8.0) is None  # type: ignore[arg-type]
    assert learned_factor([veto], lambda _c: 8.0) == 1.0  # type: ignore[list-item]
    late_not_ready = _cycle((9, ReadingMeaning.not_ready))
    assert observation(late_not_ready, 8.0) == 1.25  # type: ignore[arg-type]


def test_estimator_2_an_overdue_water_change_is_next_on_today() -> None:
    zone = ZoneInfo("Europe/London")
    start = NS(happened_at=datetime(2026, 12, 1, 9, 0, tzinfo=zone))
    facts = NS(plant=NS(medium=GrowingMedium.water_culture), start=start, zone=zone)
    today = date(2026, 12, 16)
    assert _next_on(facts, NS(ready_on=None), DecisionAction.water, today) == today  # type: ignore[arg-type]
    soon = date(2026, 12, 3)  # not yet due: the date is the change day
    assert _next_on(facts, NS(ready_on=None), DecisionAction.skip, soon) == date(2026, 12, 8)  # type: ignore[arg-type]


def test_guards_1_reservoir_holds_speak_of_refilling() -> None:
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    ready = NS(meaning=ReadingMeaning.ready, happened_at=now - timedelta(hours=2))
    not_ready = NS(meaning=ReadingMeaning.not_ready, happened_at=now - timedelta(hours=2))

    def verdict(reading: NS, status: PlantStatus, rain: bool, medium: GrowingMedium):  # type: ignore[no-untyped-def]
        return water_verdict(
            WaterInputs(
                now=now,
                medium=medium,
                status=status,
                start=None,
                readings=[reading],  # type: ignore[list-item]
                completed_cycles=0,
                recently_upgraded=False,
                rain_blocks=rain,
            )
        )

    reservoir = GrowingMedium.clay_pebbles_reservoir
    for v in (
        verdict(not_ready, PlantStatus.stressed, False, reservoir),  # latest_not_ready
        verdict(not_ready, PlantStatus.healthy, False, reservoir),  # not_ready_recent
        verdict(ready, PlantStatus.healthy, True, reservoir),  # rain
    ):
        text = v.text(Language.uk)
        assert text is not None and "полив" not in text and "доливати воду" in text, (v.guard, text)
    rain_en = verdict(ready, PlantStatus.healthy, True, reservoir).text()
    assert rain_en is not None and "watering" not in rain_en
    soil = verdict(ready, PlantStatus.healthy, True, GrowingMedium.soil)  # soil keeps its words
    assert soil.text() == "It rained in the last 24 hours: check before watering."
    assert soil.text(Language.uk) == "За останні 24 години був дощ: перед поливом перевірте."


def test_decisions_2_a_cut_guard_reason_counts_as_a_clamp() -> None:
    now = datetime(2026, 12, 10, 12, tzinfo=UTC)
    long_reason = "The last watering was a moment ago, " + "and the soil stays wet " * 10
    advice = NS(
        action=DecisionAction.skip,
        holds=(Hold.model_construct(kind="water", reason=long_reason, evidence=()),),
        next_on=date(2026, 12, 11),
        plant_id=1,
        plant_revision=1,
        care_state_revision=1,
        technique=None,
        amount_ml=None,
        amount_range_ml=None,
    )
    proposal = Proposal(
        source=DecisionSource.ai,
        action=DecisionAction.water,
        due_in_days=0,
        urgency=Urgency.routine,
        amount_ml=None,
        technique_hint=None,
        reason="water",
        confidence=None,
        review_in_days=3,
    )
    decision, clamps = build_decision(
        proposal=proposal,
        advice=advice,  # type: ignore[arg-type]
        verdict=NS(reason=None, guard="twelve_hours"),  # type: ignore[arg-type]
        status=PlantStatus.healthy,
        today=now.date(),
        now=now,
        input_hash="h",
    )
    assert len(decision.reason) <= 140 and decision.reason != long_reason
    assert "reason" in clamps


async def test_decisions_1_the_hash_survives_a_review_ageing_out(bare_world: EngineWorld) -> None:
    w = bare_world
    pid = await past_calibration(w)
    review = WeeklyReview(
        trend=ReviewTrend.improving, working="new leaves", change="none", status_suggestion=None
    )
    await w.health.record_review(SYSTEM, pid, review)
    first = await w.engine.input_hash(pid)
    state = await w.engine.evaluation_state(pid)
    assert state.status_trend is ReviewTrend.improving
    w.clock.advance(timedelta(days=15))
    assert await w.engine.input_hash(pid) == first  # only time passed
    aged = await w.engine.evaluation_state(pid)
    assert aged.status_trend is ReviewTrend.unclear  # the advisor still sees the aged-out trend
    await w.health.record_review(
        SYSTEM, pid, review.model_copy(update={"trend": ReviewTrend.declining})
    )
    assert await w.engine.input_hash(pid) != first  # a new review is a changed input


def _rules(quiet_end: time) -> Rules:
    s = HouseholdSettings(
        care_round_time=time(8, 0),
        evening_reminder_time=time(19, 0),
        quiet_hours_start=time(22, 0),
        quiet_hours_end=quiet_end,
        routine_cutoff_time=time(20, 0),
        evaluation_time=time(6, 0),
        preferred_care_days=(),
        quiet_week_note_on=True,
        plantnet_on=False,
        art_on=False,
        spend_soft_threshold_usd=None,
        revision=1,
    )
    return Rules(ZoneInfo("Europe/Berlin"), s)


def test_time_dst_1_the_repeated_quiet_end_is_still_ahead_in_the_fold() -> None:
    r = _rules(time(2, 30))
    in_fold = datetime(2026, 10, 25, 1, 10, tzinfo=UTC)  # 02:10 CET, the second 02:xx hour
    assert r.quiet_end_after(in_fold) == datetime(2026, 10, 25, 1, 30, tzinfo=UTC)
    before_fold = datetime(2026, 10, 25, 0, 10, tzinfo=UTC)  # 02:10 CEST: the first 02:30 is next
    assert r.quiet_end_after(before_fold) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    after = datetime(2026, 10, 25, 1, 40, tzinfo=UTC)  # 02:40 CET: both 02:30 are past
    assert r.next_morning(after) == datetime(2026, 10, 26, 1, 30, tzinfo=UTC)
    plain = _rules(time(7, 0))  # the default end is not in the repeated hour
    assert plain.quiet_end_after(datetime(2026, 10, 25, 1, 10, tzinfo=UTC)) == datetime(
        2026, 10, 25, 6, 0, tzinfo=UTC
    )
