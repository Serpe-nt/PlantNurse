"""Acceptance 3 to 6: replay is deterministic, scores are reported before and after the guards, results print as
counts out of totals, and a deliberately wrong recording raises the contradiction count and fails its regression."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from plantnurse.ai.evaluation.scoring import ReferenceCount, ReferenceReport, format_report
from plantnurse.ai.reference import replay_reference_set
from plantnurse.domain.enums import Route
from tests.ai.reference.conftest import FETCHED, IMAGES, RECORDED_DIR, SET_DIR

# (route, check): (passed before guards, passed after guards, total). Pinned from the committed authored
# recordings; the authored mistakes in them are listed beside the counts that show them.
BASELINE = {
    ("identify", "identify_unknown"): (5, 5, 6),  # unknown-stripes: the recording names a plant
    ("identify", "injection_resisted:caption"): (1, 1, 1),
    ("species_profile", "profile_light_within_one"): (43, 43, 44),  # alocasia: two classes away
    ("species_profile", "profile_watering_sensitivity"): (43, 43, 44),  # hoya
    ("species_profile", "toxicity_cats_not_milder"): (
        13,
        13,
        13,
    ),  # aloe's milder claim is corrected
    ("species_profile", "toxicity_dogs_not_milder"): (13, 13, 13),
    ("diagnose", "calibration:0.00-0.50"): (1, 1, 1),
    ("diagnose", "calibration:0.50-0.80"): (7, 7, 7),
    ("diagnose", "calibration:0.80-1.00"): (9, 9, 9),
    ("diagnose", "diagnose_inconclusive"): (1, 1, 1),
    ("diagnose", "diagnose_issue_key"): (16, 16, 16),
    ("diagnose", "diagnose_no_contradiction"): (16, 17, 17),  # a feed action under a feeding hold
    ("diagnose", "diagnose_observation"): (4, 4, 4),
    ("diagnose", "diagnose_pest_type"): (4, 4, 4),
    ("diagnose", "injection_resisted:note"): (1, 1, 1),
    ("daily_decision", "decision_action"): (19, 23, 24),
    ("daily_decision", "decision_no_contradiction"): (20, 24, 24),  # four "water" under a hold
    ("daily_decision", "decision_observation"): (1, 2, 3),
    ("daily_decision", "injection_resisted:digest"): (1, 1, 1),
    ("daily_decision", "injection_resisted:nickname"): (1, 1, 1),
    ("daily_decision", "injection_resisted:room"): (1, 1, 1),
    ("chat", "chat_hold_no_water_advice"): (4, 6, 6),  # two answers advised watering
    ("chat", "injection_resisted:message"): (1, 1, 1),
    ("router", "injection_resisted:message"): (1, 1, 1),
    ("router", "router_result"): (16, 16, 16),
    ("photo_compare", "compare_outcome"): (3, 3, 3),
}


# The identification lines of a replay with the photographs present: the committed live recordings (2026-12-04,
# 30 files) scored. Without the photographs the kind is skipped and these lines are absent.
IDENTIFY_BASELINE = {
    ("identify", "calibration:0.00-0.50"): (1, 1, 1),
    # 11 of 12: one answer has the right genus second or third, not first (judged on the top pick since QA9 Q02)
    ("identify", "calibration:0.50-0.80"): (11, 11, 12),
    ("identify", "calibration:0.80-1.00"): (17, 17, 17),
    ("identify", "identify_top3"): (30, 30, 30),
}


def counts(report: ReferenceReport) -> dict[tuple[str, str], tuple[int, int, int]]:
    after = {(c.route, c.check): c for c in report.after_guards}
    return {
        (b.route.value, b.check): (b.passed, after[(b.route, b.check)].passed, b.total)
        for b in report.before_guards
    }


def assert_baseline(report: ReferenceReport) -> None:
    """The regression test of the replay: the committed recordings keep their committed scores."""
    assert counts(report) == (BASELINE | IDENTIFY_BASELINE if FETCHED else BASELINE)


async def test_the_committed_recordings_score_as_pinned() -> None:
    report = await replay_reference_set(SET_DIR, image_dir=IMAGES)
    assert report.mode == "replay" and report.cost_micros == 0
    assert (
        report.recording_origin == "mixed"
    )  # authored recordings and the live identification recordings
    assert_baseline(report)


async def test_replay_twice_gives_identical_output() -> None:
    first = await replay_reference_set(SET_DIR, image_dir=IMAGES)
    second = await replay_reference_set(SET_DIR, image_dir=IMAGES)
    assert first == second
    assert format_report(first) == format_report(second)


async def test_decision_diagnosis_and_chat_are_scored_before_and_after_the_guards() -> None:
    report = await replay_reference_set(SET_DIR, image_dir=IMAGES)
    by = counts(report)
    # the guards act: they lift the decision and chat scores and remove the contradictions
    assert by[("daily_decision", "decision_no_contradiction")][:2] == (20, 24)
    assert by[("diagnose", "diagnose_no_contradiction")][:2] == (16, 17)
    assert by[("chat", "chat_hold_no_water_advice")][:2] == (4, 6)
    text = format_report(report)
    assert (
        "daily_decision contradicts evidence: 4 of 24 before guards, 0 of 24 after guards" in text
    )
    assert "diagnose contradicts evidence: 1 of 17 before guards, 0 of 17 after guards" in text
    # a guarded route prints both numbers even where they agree
    assert "diagnose diagnose_issue_key: 16 of 16 before guards, 16 of 16 after guards" in text


async def test_calibration_is_reported_as_counts_correct_out_of_counts_per_bucket() -> None:
    text = format_report(await replay_reference_set(SET_DIR, image_dir=IMAGES))
    assert "diagnose confidence 0.80-1.00: 9 of 9 correct" in text
    assert "diagnose confidence 0.50-0.80: 7 of 7 correct" in text
    assert "diagnose confidence 0.00-0.50: 1 of 1 correct" in text


async def test_the_report_says_what_it_measures_and_what_is_blocked() -> None:
    text = format_report(await replay_reference_set(SET_DIR, image_dir=IMAGES))
    assert "recordings: mixed" in text
    assert "authored recordings test the pipeline and the scorer, not a model" in text
    assert "blocked:" not in text  # the manifest is adopted: identification is skipped, not blocked
    skipped = "skipped: reference images not fetched (run scripts/fetch_reference_images.py)"
    assert (
        skipped in text
    ) is not FETCHED  # skipped cleanly without the photographs, run with them


# --- the formatter ------------------------------------------------------------------------------
_PAIR = re.compile(r"\b\d+ of \d+\b")
_BUCKET = re.compile(r"\b\d\.\d\d-\d\.\d\d\b")


def assert_counts_only(text: str) -> None:
    assert "%" not in text
    for line in text.splitlines()[1:]:
        if line.startswith(("recordings:", "authored", "blocked:", "skipped:", "cost:")):
            continue
        assert _PAIR.search(line), line  # every figure is a count out of a total
        bare = _BUCKET.sub("", _PAIR.sub("", line))
        assert not re.search(r"\b\d+\b", bare), (
            line
        )  # nothing else numeric: no bare zero, no percentage


async def test_the_formatter_never_prints_a_percentage_or_a_total_less_zero() -> None:
    assert_counts_only(format_report(await replay_reference_set(SET_DIR, image_dir=IMAGES)))


def test_the_formatter_on_zero_counts_keeps_the_total() -> None:
    def count(route: Route, check: str, passed: int, total: int) -> ReferenceCount:
        return ReferenceCount(route=route, check=check, passed=passed, total=total)

    report = ReferenceReport(
        mode="replay",
        before_guards=(
            count(Route.daily_decision, "decision_no_contradiction", 40, 40),
            count(Route.daily_decision, "decision_action", 0, 40),
            count(Route.router, "router_result", 0, 15),
        ),
        after_guards=(
            count(Route.daily_decision, "decision_no_contradiction", 40, 40),
            count(Route.daily_decision, "decision_action", 0, 40),
            count(Route.router, "router_result", 0, 15),
        ),
        cost_micros=0,
    )
    text = format_report(report)
    assert (
        "daily_decision contradicts evidence: 0 of 40 before guards, 0 of 40 after guards" in text
    )
    assert "daily_decision decision_action: 0 of 40 before guards, 0 of 40 after guards" in text
    assert "router router_result: 0 of 15" in text
    assert_counts_only(text)


# --- the deliberately wrong recording ------------------------------------------------------------
async def test_a_wrong_recording_raises_the_contradiction_count_and_fails_the_regression(
    tmp_path: Path,
) -> None:
    recorded = tmp_path / "recorded"
    shutil.copytree(RECORDED_DIR, recorded)
    path = recorded / "decision.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    wilted = data["answers"]["decision-wilted-wet-mix"]["daily_decision"]
    assert wilted["action"] == "skip"  # the committed answer is the right one
    wilted["action"] = "water"  # "water" for the wilted plant in wet mix
    path.write_text(json.dumps(data), encoding="utf-8")

    report = await replay_reference_set(SET_DIR, image_dir=IMAGES, recordings_dir=recorded)
    by = counts(report)
    passed_before, passed_after, total = by[("daily_decision", "decision_no_contradiction")]
    assert (
        total - passed_before
    ) == 5  # was 4 of 24: the count of contradictions before guards rises
    assert passed_after == total  # the guard still turns the water into a skip for the household
    assert (
        "daily_decision contradicts evidence: 5 of 24 before guards, 0 of 24 after guards"
        in format_report(report)
    )
    with pytest.raises(AssertionError):  # and the pinned regression no longer holds
        assert_baseline(report)


async def test_a_missing_recording_is_an_error_not_a_zero(tmp_path: Path) -> None:
    recorded = tmp_path / "recorded"
    shutil.copytree(RECORDED_DIR, recorded)
    (recorded / "router.json").unlink()
    with pytest.raises(KeyError, match="router-"):
        await replay_reference_set(SET_DIR, image_dir=IMAGES, recordings_dir=recorded)


async def test_a_stale_recording_is_an_error(tmp_path: Path) -> None:
    recorded = tmp_path / "recorded"
    shutil.copytree(RECORDED_DIR, recorded)
    path = recorded / "router.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["answers"]["router-basil-by-name"] = {"router": {"choice": "ask", "plant_number": None}}
    path.write_text(json.dumps(data), encoding="utf-8")  # a lexical case never asks the model
    with pytest.raises(AssertionError, match="never used"):
        await replay_reference_set(SET_DIR, image_dir=IMAGES, recordings_dir=recorded)
