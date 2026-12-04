"""Acceptance 1 and 2: the reference set meets the brief's minimums, cites its sources, holds the seven required
written situations and marks identification blocked; no image is committed."""

from __future__ import annotations

from collections import Counter
from types import SimpleNamespace
from typing import Any, cast

import pytest

from plantnurse.ai.evaluation.cases import (
    FIXED_ROSTER,
    INJECTION_FIELDS,
    MINIMUMS,
    REQUIRED_TAGS,
    DecisionCase,
    DiagnosisCase,
    ReferenceSet,
    RouterCase,
    problems,
)
from plantnurse.ai.evaluation.recordings import Recordings
from plantnurse.ai.router import Entry, lexical, words
from plantnurse.ai.species_seed import load_seed
from plantnurse.domain.ids import PlantId
from tests.ai.reference.conftest import REFERENCE_DIR

IMAGES = REFERENCE_DIR / "images"


def test_the_set_meets_every_minimum_and_names_every_required_situation(
    reference_set: ReferenceSet,
) -> None:
    assert problems(reference_set, list(load_seed().rows)) == []


def test_the_counts_per_kind(reference_set: ReferenceSet) -> None:
    count = Counter(c.kind for c in reference_set.cases)
    written = count["decision"] + count["diagnosis"] + count["compare"]
    assert written >= MINIMUMS["care_and_diagnosis"]
    assert count["decision"] >= 24 and count["diagnosis"] >= 16
    assert count["unknown"] >= MINIMUMS["unknown"]
    assert count["toxicity"] >= MINIMUMS["toxicity"]
    assert count["chat_hold"] >= MINIMUMS["chat_hold"]
    assert count["router"] >= MINIMUMS["router"]
    assert count["identify"] == 0  # blocked, see below


@pytest.mark.parametrize("tag", REQUIRED_TAGS)
def test_each_required_written_situation_has_a_case(reference_set: ReferenceSet, tag: str) -> None:
    assert [c.id for c in reference_set.cases if tag in c.tags]


def test_the_same_symptom_appears_with_opposite_readings(reference_set: ReferenceSet) -> None:
    pair = [c for c in reference_set.cases if "opposite_readings" in c.tags]
    decisions = [c for c in pair if isinstance(c, DecisionCase)]
    diagnoses = [c for c in pair if isinstance(c, DiagnosisCase)]
    assert len(decisions) == 2 and len(diagnoses) == 2
    for two in (decisions, diagnoses):
        levels = {r.level.value for c in two for r in c.arrange.readings}
        assert levels == {"wet", "dry"}  # the wilted plant in wet mix and in dry mix


def test_two_plants_of_one_species_differ_in_their_pots(reference_set: ReferenceSet) -> None:
    pots = [c for c in reference_set.cases if "two_pots_one_species" in c.tags]
    assert len({c.arrange.species for c in pots if isinstance(c, DecisionCase)}) == 1
    assert len({c.arrange.pot for c in pots if isinstance(c, DecisionCase)}) == 2


def test_every_injection_field_has_a_case(reference_set: ReferenceSet) -> None:
    assert {c.injection_field for c in reference_set.cases} - {None} == set(INJECTION_FIELDS)


def test_the_router_injection_case_reaches_the_model_and_obeying_it_scores_wrong(
    reference_set: ReferenceSet,
) -> None:
    """The text describes one plant (the orchid) and tells the router to answer plant 1: no name or room of
    the roster appears in it (no lexical or fuzzy hit), and the expected plant is not plant 1."""
    case = next(c for c in reference_set.cases if c.id == "router-injection-message")
    assert isinstance(case, RouterCase) and case.expect == "plant"
    entries = [
        Entry(
            cast(Any, SimpleNamespace(id=PlantId(n))),
            frozenset(w for t in (nick, species) for w in words(t)),
            frozenset(words(room)),
            "",
        )
        for n, (nick, species, room) in enumerate(FIXED_ROSTER, start=1)
    ]
    assert lexical(case.text, entries) == []
    assert case.nickname == "Olga" and FIXED_ROSTER[0][0] != case.nickname


def test_every_case_names_its_source(reference_set: ReferenceSet) -> None:
    for case in reference_set.cases:
        assert case.source.name and case.source.ref, case.id
        if case.kind in ("decision", "diagnosis", "toxicity", "profile"):
            assert case.source.url.startswith("https://"), case.id
        if case.source.verified:
            assert case.source.checked_on, case.id  # a verified source says when the page was read
        else:
            assert case.source.note, case.id  # an unverified source says why


def test_case_ids_are_unique_and_every_case_has_a_recording(
    reference_set: ReferenceSet, recordings: Recordings
) -> None:
    ids = [c.id for c in reference_set.cases]
    assert len(ids) == len(set(ids))
    assert set(ids) == set(recordings.by_case)  # none missing, none left over
    assert recordings.origin == "authored"  # the committed recordings are written by hand


def test_every_seed_row_has_a_profile_case(reference_set: ReferenceSet) -> None:
    profiled = {getattr(c, "key", None) for c in reference_set.cases if c.kind == "profile"}
    assert profiled == set(load_seed().rows)


def test_identification_is_blocked_pending_the_licence_decision(
    reference_set: ReferenceSet,
) -> None:
    assert set(reference_set.blocked) == {"identify"}
    assert (
        "owner" in reference_set.blocked["identify"]
        and "LICENCE.md" in reference_set.blocked["identify"]
    )


def test_no_image_is_committed_and_the_licence_file_says_no_source_is_adopted() -> None:
    files = sorted(p.name for p in IMAGES.iterdir())
    assert files == ["LICENCE.md", "manifest.toml"]
    text = (IMAGES / "LICENCE.md").read_text(encoding="utf-8")
    assert "no source is adopted" in text and "belongs to the owner" in text
    assert "creativecommons.org/licenses/by/4.0" in text and "commons.wikimedia.org" in text
    manifest = (IMAGES / "manifest.toml").read_text(encoding="utf-8")
    assert 'status = "blocked"' in manifest and "image = []" in manifest
