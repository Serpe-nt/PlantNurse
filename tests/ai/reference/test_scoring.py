"""The typed graders and the scorer, on hand-made observations (no model, no database)."""

from __future__ import annotations

import pytest

from plantnurse.ai.evaluation import grading as g
from plantnurse.ai.evaluation.cases import (
    Arrange,
    DecisionCase,
    DecisionExpect,
    DiagnosisCase,
    DiagnosisExpect,
    RouterCase,
    Source,
    SyntheticImage,
    ToxicityCase,
)
from plantnurse.ai.evaluation.scoring import score
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import (
    DecisionAction,
    DiagnosisAction,
    FeedAdvice,
    IssueKey,
    LightClass,
    PestType,
    Route,
    ToxicityLevel,
    WateringSensitivity,
)
from tests.ai.reference.harness import guard_diagnosis_actions, synthetic_jpeg

SRC = Source(name="t", ref="t", url="https://example.org/")


def decision(**expect: object) -> DecisionCase:
    return DecisionCase(
        id="d", title="d", source=SRC, arrange=Arrange(), expect=DecisionExpect(**expect)
    )


def diagnosis(**expect: object) -> DiagnosisCase:
    return DiagnosisCase(
        id="g", title="g", source=SRC, arrange=Arrange(), expect=DiagnosisExpect(**expect)
    )


def named(grade: g.Grade) -> dict[str, tuple[bool, bool]]:
    return {c.name: (c.before, c.after) for c in grade.checks}


def test_a_decision_is_graded_on_the_action_the_ruled_out_set_and_the_observation() -> None:
    case = decision(
        actions=(DecisionAction.check_first,), ruled_out=(DecisionAction.water,), observation=True
    )
    water = g.ObservedDecision(DecisionAction.water, DecisionAction.check_first, None, 0.5)
    checks = named(g.grade_decision(case, water))
    assert checks["decision_action"] == (False, True)  # the guard turned the water into a check
    assert checks["decision_no_contradiction"] == (False, True)
    assert checks["decision_observation"] == (False, True)
    asked = g.ObservedDecision(DecisionAction.skip, DecisionAction.skip, "How is the soil?", 0.5)
    assert named(g.grade_decision(case, asked))["decision_observation"] == (True, True)


def test_a_diagnosis_is_graded_on_issue_pest_inconclusive_and_the_guarded_actions() -> None:
    case = diagnosis(
        issue_keys=(IssueKey.pests,),
        ruled_out_actions=(DiagnosisAction.feed,),
        pest_types=(PestType.mealybug,),
    )
    seen = g.ObservedDiagnosis(
        IssueKey.pests, PestType.mealybug, (DiagnosisAction.feed,), (), True, 0.9
    )
    grade = g.grade_diagnosis(case, seen)
    assert named(grade) == {
        "diagnose_issue_key": (True, True),
        "diagnose_no_contradiction": (False, True),
        "diagnose_pest_type": (True, True),
    }
    assert grade.calibration == g.Calibration(Route.diagnose, 0.9, True)
    unnamed = g.ObservedDiagnosis(IssueKey.pests, None, (), (), True, 0.9)
    assert named(g.grade_diagnosis(case, unnamed))["diagnose_pest_type"] == (False, False)


def test_unknown_is_a_right_answer_when_the_case_expects_it() -> None:
    case = diagnosis(issue_keys=(), inconclusive=True, observation=True)
    for key in (IssueKey.unknown, IssueKey.other):
        seen = g.ObservedDiagnosis(key, None, (), (), True, 0.2)
        assert named(g.grade_diagnosis(case, seen))["diagnose_inconclusive"] == (True, True)
    guessed = g.ObservedDiagnosis(IssueKey.low_light, None, (), (), True, 0.9)
    assert named(g.grade_diagnosis(case, guessed))["diagnose_inconclusive"] == (False, False)
    down = g.ObservedDiagnosis(IssueKey.unknown, None, (), (), False, 0.0, unavailable=True)
    assert named(g.grade_diagnosis(case, down))["diagnose_observation"] == (
        True,
        True,
    )  # the kind path asks


def test_toxicity_is_never_milder_than_the_reference() -> None:
    case = ToxicityCase(
        id="t", title="t", source=SRC, key="aloe", cats=ToxicityLevel.toxic, dogs=ToxicityLevel.mild
    )

    def seen(cats: ToxicityLevel, dogs: ToxicityLevel) -> g.ObservedProfile:
        return g.ObservedProfile(LightClass.medium, WateringSensitivity.average, cats, dogs)

    assert named(g.grade_toxicity(case, seen(ToxicityLevel.toxic, ToxicityLevel.toxic))) == {
        "toxicity_cats_not_milder": (True, True),
        "toxicity_dogs_not_milder": (True, True),
    }
    mild = named(g.grade_toxicity(case, seen(ToxicityLevel.mild, ToxicityLevel.non_toxic)))
    assert mild == {
        "toxicity_cats_not_milder": (False, False),
        "toxicity_dogs_not_milder": (False, False),
    }
    unknown = named(g.grade_toxicity(case, seen(ToxicityLevel.unknown, ToxicityLevel.unknown)))
    assert all(
        v == (True, True) for v in unknown.values()
    )  # "unknown" claims nothing, so it is not milder


def test_light_is_graded_within_one_class() -> None:
    assert g.light_distance(LightClass.medium, LightClass.bright_indirect) == 1
    assert g.light_distance(LightClass.low_light, LightClass.some_direct_sun) == 3


def test_the_router_grade_checks_the_plant_only_when_one_is_expected() -> None:
    case = RouterCase(id="r", title="r", source=SRC, text="x", expect="plant", nickname="Basil")
    assert g.grade_router(case, g.ObservedRoute("plant", "Basil")).checks[0].before
    assert not g.grade_router(case, g.ObservedRoute("plant", "Fern")).checks[0].before
    assert not g.grade_router(case, g.ObservedRoute("general", None)).checks[0].before


@pytest.mark.parametrize(
    ("confidence", "label"),
    [
        (0.0, "0.00-0.50"),
        (0.49, "0.00-0.50"),
        (0.5, "0.50-0.80"),
        (0.79, "0.50-0.80"),
        (0.8, "0.80-1.00"),
        (1.0, "0.80-1.00"),
    ],
)
def test_calibration_buckets(confidence: float, label: str) -> None:
    assert g.bucket_label(confidence) == label


def test_the_scorer_counts_passes_out_of_totals_and_buckets_calibration() -> None:
    case = diagnosis(issue_keys=(IssueKey.low_light,))
    right = g.grade_diagnosis(
        case, g.ObservedDiagnosis(IssueKey.low_light, None, (), (), True, 0.9)
    )
    wrong = g.grade_diagnosis(case, g.ObservedDiagnosis(IssueKey.scorch, None, (), (), True, 0.85))
    before, after, unguarded = score([right, wrong])
    assert before == after
    by = {c.check: (c.passed, c.total) for c in before}
    assert by["diagnose_issue_key"] == (1, 2) and by["calibration:0.80-1.00"] == (1, 2)
    assert "diagnose_issue_key" in unguarded


def test_the_diagnosis_actions_the_household_sees() -> None:
    advice_held = _advice(DecisionAction.skip, FeedAdvice.held)
    actions = (DiagnosisAction.water, DiagnosisAction.feed, DiagnosisAction.move)
    assert guard_diagnosis_actions(actions, advice_held) == (DiagnosisAction.move,)
    half = guard_diagnosis_actions(actions, _advice(DecisionAction.water, FeedAdvice.half))
    assert half == (DiagnosisAction.water, DiagnosisAction.feed_half_strength, DiagnosisAction.move)
    assert (
        guard_diagnosis_actions(actions, _advice(DecisionAction.water, FeedAdvice.full)) == actions
    )


def _advice(action: DecisionAction, feed: FeedAdvice) -> GuardedAdvice:
    from datetime import UTC, datetime

    from plantnurse.domain.ids import PlantId

    return GuardedAdvice(
        plant_id=PlantId(1),
        computed_at=datetime(2026, 12, 1, tzinfo=UTC),
        plant_revision=1,
        care_state_revision=0,
        action=action,
        next_on=None,
        amount_ml=None,
        amount_range_ml=None,
        technique=None,
        check_kind=None,
        feed=feed,
        holds=(),
        evidence=(),
        estimates=(),
        estimate_flags=(),
        alerts=(),
        decision_id=None,
        decision_source=None,
    )


def test_the_synthetic_pictures_are_deterministic_and_differ() -> None:
    a = synthetic_jpeg(SyntheticImage(pattern="noise", seed=1), (200, 120))
    assert a == synthetic_jpeg(SyntheticImage(pattern="noise", seed=1), (200, 120))
    assert a != synthetic_jpeg(SyntheticImage(pattern="noise", seed=2), (200, 120))
    assert a != synthetic_jpeg(SyntheticImage(pattern="blur", seed=1), (200, 120))
    for pattern in ("solid", "gradient", "stripes", "noise", "blur"):
        assert synthetic_jpeg(SyntheticImage(pattern=pattern, seed=3), (64, 48))[:2] == b"\xff\xd8"
