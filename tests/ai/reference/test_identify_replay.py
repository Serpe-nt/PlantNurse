"""Identification in the replay and the live run: no dependence on fetched photographs in a replay, a clear error
when a live run lacks them, and live recordings of the identify kind replayed when the images are present."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from plantnurse.ai.evaluation.cases import IdentifyCase, ReferenceSet, SyntheticImage
from plantnurse.ai.evaluation.recordings import load_recordings, save_recordings
from plantnurse.ai.evaluation.scoring import format_report
from plantnurse.ai.reference import ReferenceUnavailable, replay_reference_set
from tests.ai.reference.conftest import NO_IMAGES, RECORDED_DIR, SET_DIR
from tests.ai.reference.harness import synthetic_jpeg
from tests.ai.reference.test_replay import IDENTIFY_BASELINE
from tests.fakes.factories_edges import identify_output


def identify_cases(ref: ReferenceSet) -> list[IdentifyCase]:
    return [c for c in ref.cases if isinstance(c, IdentifyCase)]


def fetch_pretend(ref: ReferenceSet, folder: Path) -> None:
    """Put a small picture where the downloader would put each photograph."""
    for n, case in enumerate(
        identify_cases(ref)
    ):  # distinct bytes: an identical picture would be reused
        jpeg = synthetic_jpeg(SyntheticImage(pattern="noise", seed=n), (320, 240))
        path = folder / case.image_files[0]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(jpeg)


def record_identify(ref: ReferenceSet, folder: Path, *, wrong: str | None = None) -> None:
    answers = {}
    for case in identify_cases(ref):
        genus = "Wrongia" if case.id == wrong else case.genus.capitalize()
        answers[case.id] = {
            "identify": identify_output(0.9, 0.3, names=[f"{genus} sp", "Other sp"]).model_dump(
                mode="json"
            )
        }
    save_recordings(folder, "identify", answers, origin="live", recorded_on="2026-12-05")


async def test_a_replay_without_the_photographs_skips_identification_and_says_so(
    reference_set: ReferenceSet,
) -> None:
    assert len(identify_cases(reference_set)) == 30
    report = await replay_reference_set(SET_DIR, image_dir=NO_IMAGES)
    text = format_report(report)
    assert report.skipped == (
        "reference images not fetched (run scripts/fetch_reference_images.py); "
        "identify cases not run: 30",
    )
    assert "skipped: reference images not fetched (run scripts/fetch_reference_images.py)" in text
    assert not any(c.check == "identify_top3" for c in report.before_guards)


async def test_the_live_identify_recordings_are_replayed_when_the_photographs_are_present(
    reference_set: ReferenceSet, tmp_path: Path
) -> None:
    images, recorded = tmp_path / "images", tmp_path / "recorded"
    shutil.copytree(RECORDED_DIR, recorded, dirs_exist_ok=True)
    fetch_pretend(reference_set, images)
    wrong = identify_cases(reference_set)[0].id
    record_identify(reference_set, recorded, wrong=wrong)
    assert "identify" in load_recordings(recorded).by_case.get(wrong, {})  # origin live is accepted
    report = await replay_reference_set(SET_DIR, image_dir=images, recordings_dir=recorded)
    top3 = next(c for c in report.before_guards if c.check == "identify_top3")
    assert (top3.passed, top3.total) == (29, 30)
    assert report.skipped == () and report.recording_origin == "mixed"
    assert "identify identify_top3: 29 of 30" in format_report(report)


async def test_photographs_present_but_no_identify_recording_is_an_error(
    reference_set: ReferenceSet, tmp_path: Path
) -> None:
    images, recorded = tmp_path / "images", tmp_path / "recorded"
    shutil.copytree(RECORDED_DIR, recorded, dirs_exist_ok=True)
    (recorded / "identify.json").unlink()
    fetch_pretend(reference_set, images)
    with pytest.raises(KeyError, match="identify-"):
        await replay_reference_set(SET_DIR, image_dir=images, recordings_dir=recorded)


async def test_a_live_run_without_the_photographs_stops_before_any_call() -> None:
    class Untouched:
        def __getattr__(self, name: str) -> object:
            raise AssertionError("the client must not be used")

    with pytest.raises(ReferenceUnavailable, match=r"30 of 30 .*fetch_reference_images\.py"):
        await replay_reference_set(SET_DIR, mode="live", client=Untouched(), image_dir=NO_IMAGES)


async def test_a_live_run_of_other_kinds_does_not_need_the_photographs() -> None:
    # the check only concerns the identify kind: a run limited to router cases gets past it
    with pytest.raises(AssertionError, match="client must not be used"):

        class Untouched:
            def __getattr__(self, name: str) -> object:
                raise AssertionError("the client must not be used")

        await replay_reference_set(
            SET_DIR,
            mode="live",
            client=Untouched(),
            image_dir=NO_IMAGES,
            only_kinds=frozenset({"router"}),
        )


async def test_the_committed_live_identify_recordings_score_as_pinned_on_any_checkout(
    reference_set: ReferenceSet, tmp_path: Path
) -> None:
    """Stand-in photographs, the committed live recordings: the identification counts do not depend on data/."""
    images = tmp_path / "images"
    fetch_pretend(reference_set, images)
    report = await replay_reference_set(SET_DIR, image_dir=images)
    got = {
        (c.route.value, c.check): (c.passed, c.total)
        for c in report.before_guards
        if c.route.value == "identify"
        and (c.check.startswith("calibration") or c.check.endswith("top3"))
    }
    assert got == {k: v[::2] for k, v in IDENTIFY_BASELINE.items()}
    assert report.skipped == ()
