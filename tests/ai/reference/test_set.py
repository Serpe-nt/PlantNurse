"""Acceptance 1 and 2: the reference set meets the brief's minimums, cites its sources, holds the seven required
written situations and marks identification blocked; no image is committed."""

from __future__ import annotations

import re
import shutil
import tomllib
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from urllib.parse import unquote

import pytest
from scripts.fetch_reference_images import REQUIRED

from plantnurse.ai.evaluation.cases import (
    FIXED_ROSTER,
    INJECTION_FIELDS,
    MINIMUMS,
    REQUIRED_TAGS,
    DecisionCase,
    DiagnosisCase,
    IdentifyCase,
    ReferenceSet,
    RouterCase,
    image_file_name,
    load_set,
    problems,
)
from plantnurse.ai.evaluation.recordings import Recordings
from plantnurse.ai.router import Entry, lexical, words
from plantnurse.ai.species_seed import load_seed
from plantnurse.domain.ids import PlantId
from tests.ai.reference.conftest import REFERENCE_DIR, SET_DIR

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
    assert (
        count["identify"] == MINIMUMS["identify"]
    )  # the 30 files left in the adopted manifest, read from it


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
    # the identification answers are live (recorded 2026-12-04); every other kind is written by hand
    assert recordings.origins == {"authored", "live"}


def test_every_seed_row_has_a_profile_case(reference_set: ReferenceSet) -> None:
    profiled = {getattr(c, "key", None) for c in reference_set.cases if c.kind == "profile"}
    assert profiled == set(load_seed().rows)


def test_identification_is_read_from_the_adopted_manifest(reference_set: ReferenceSet) -> None:
    assert reference_set.blocked == {}
    assert sum(c.kind == "identify" for c in reference_set.cases) == len(manifest()["image"])


def test_a_manifest_that_is_not_adopted_blocks_identification(tmp_path: Path) -> None:
    for status in ("proposed", "blocked"):
        shutil.copytree(IMAGES, tmp_path / status / "images")
        shutil.copytree(SET_DIR, tmp_path / status / "set")
        path = tmp_path / status / "images" / "manifest.toml"
        path.write_text(
            path.read_text(encoding="utf-8").replace(
                'status = "adopted"', f'status = "{status}"', 1
            ),
            encoding="utf-8",
        )
        ref = load_set(tmp_path / status / "set")
        assert not [c for c in ref.cases if c.kind == "identify"]
        assert "owner" in ref.blocked["identify"] or "adopted" in ref.blocked["identify"]
        assert status in ref.blocked["identify"] and "LICENCE.md" in ref.blocked["identify"]


def test_no_image_is_committed_and_the_licence_file_says_the_list_is_adopted() -> None:
    files = sorted(p.name for p in IMAGES.iterdir())
    assert files == ["LICENCE.md", "manifest.toml"]
    text = (IMAGES / "LICENCE.md").read_text(encoding="utf-8")
    assert "adopted by the owner on 2026-12-04" in text and "all 33 files" in text
    assert "Wikimedia Commons" in text and "CC BY-SA" in text and "GFDL-only" in text
    assert "creativecommons.org/licenses/by/4.0" in text


def manifest() -> dict[str, Any]:
    return tomllib.loads((IMAGES / "manifest.toml").read_text(encoding="utf-8"))


ACCEPTED = re.compile(r"^(CC0|CC BY(-SA)? \d\.\d)$")


def test_the_adopted_manifest_follows_the_selection_rules() -> None:
    data = manifest()
    images = data["image"]
    assert data["status"] == "adopted" and data["source"] == "Wikimedia Commons"
    genera = {i["genus"] for i in images}
    assert len(images) >= 30 and len(genera) >= 12
    assert genera <= {r.key for r in load_seed().rows.values() if " " not in r.key}
    assert len({i["url"] for i in images}) == len(images)
    for i in images:
        assert all(i.get(k) for k in REQUIRED), i["page_url"]
        assert ACCEPTED.match(i["licence"]), i["licence"]  # no NC, ND, GFDL-only or unnamed licence
        assert i["licence_url"].startswith(
            ("https://creativecommons.org/", "http://creativecommons.org/")
        )
        assert i["page_url"].startswith("https://commons.wikimedia.org/wiki/File:")
        assert i["url"].startswith("https://upload.wikimedia.org/")
        assert (
            i["category"].removeprefix("Category:").removeprefix("Potted ").split(" ")[0].lower()
            == i["genus"]
        )
        assert "@" not in i["author"]  # no personal address in the repository


def test_the_image_file_name_is_the_path_without_query_or_escapes() -> None:
    url = (
        "https://upload.wikimedia.org/wikipedia/commons/3/3f/Philodendron_Scandens_-_Micka%C3%ABl_-_1.jpg"
        "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content=original"
    )
    assert image_file_name(url) == "Philodendron_Scandens_-_Mickaël_-_1.jpg"
    assert image_file_name("https://x.org/a/b%20c.jpg") == "b c.jpg"


def test_authors_carry_no_email_and_no_markup_escape() -> None:
    authors = {i["page_url"].split("File:", 1)[1]: i["author"] for i in manifest()["image"]}
    assert authors["Crassula_ovata_%2B_Florero.jpg"] == "Arch. Attilio Mileto"
    assert all("@" not in a and "<" not in a and "&amp;" not in a for a in authors.values())


def test_the_manifest_becomes_identification_cases(reference_set: ReferenceSet) -> None:
    cases = [c for c in reference_set.cases if isinstance(c, IdentifyCase)]
    assert len(cases) == len(manifest()["image"]) >= 30
    assert {c.genus for c in cases} == {i["genus"] for i in manifest()["image"]}
    assert all(c.image_files[0].startswith(f"{c.genus}/") and c.licence for c in cases)
    for c in cases:  # the plain file name: no query string, no percent escapes
        assert not {"?", "&", "%"} & set(c.image_files[0]), c.image_files
    names = {i["page_url"].split("File:", 1)[1] for i in manifest()["image"]}
    assert {c.image_files[0].split("/", 1)[1].replace(" ", "_") for c in cases} == {
        unquote(n) for n in names
    }
    assert problems(reference_set, list(load_seed().rows)) == []
