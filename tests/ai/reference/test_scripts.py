"""Acceptance 7 and 8 (and the image fetcher): the export script, the live eval and the live pack refuse without
their approval, run end to end in dry-run on the fake client, and are never run live by a test."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from scripts import export_eval_cases, fetch_reference_images, run_live_eval, run_live_pack

from plantnurse.ai.evaluation.cases import Arrange, IdentifyCase, SyntheticImage, load_set
from plantnurse.ai.reference import (
    DEFAULT_SET_DIR,
    ReferenceUnavailable,
    load_harness,
    replay_reference_set,
)
from plantnurse.domain.ids import PlantId, SpeciesKey
from tests.ai.reference.conftest import REFERENCE_DIR, SET_DIR
from tests.ai.reference.harness import Harness
from tests.fakes.claude_client import FakeClaudeClient, Usage, ok
from tests.fakes.factories_edges import decision_output

FULL = (  # one complete image table (an http file URL: the https check refuses it)
    "[[image]]\n"
    'page_url = "https://commons.wikimedia.org/wiki/File:A.jpg"\n'
    'url = "http://x.org/a.jpg"\n'
    'genus = "ficus"\n'
    'author = "A"\n'
    'licence = "CC BY 4.0"\n'
    'licence_url = "https://creativecommons.org/licenses/by/4.0/"\n'
    'category = "Category:Ficus"\n'
)


def boom() -> object:
    raise AssertionError("the real client must not be built")


# --- run_live_eval -------------------------------------------------------------------------------
def test_the_live_eval_refuses_without_approval(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_live_eval.main([], client_factory=boom) == 2
    err = capsys.readouterr().err
    assert "refusing to run" in err and "--approved" in err and "4 to 6" in err


def test_the_live_eval_dry_run_prints_the_table_and_the_cost_and_writes_nothing(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert (
        run_live_eval.main(["--dry-run", "--out", str(tmp_path / "run")], client_factory=boom) == 0
    )
    out = capsys.readouterr().out
    assert "reference set, replay mode" in out
    assert "daily_decision contradicts evidence: 4 of 24 before guards, 0 of 24 after guards" in out
    assert "cost: $0.0000 (dry run on the fake client: nothing spent, nothing written)" in out
    assert "%" not in out and not (tmp_path / "run").exists()


def test_the_live_eval_approved_runs_on_a_client_and_records_to_a_dated_folder(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    client = FakeClaudeClient()
    client.script(
        "daily_decision",
        ok(decision_output(action="skip"), Usage(input_tokens=2_000, output_tokens=300)),  # type: ignore[arg-type]
        repeat=True,
    )
    out = tmp_path / "2026-12-03"
    code = run_live_eval.main(
        ["--approved", "--kinds", "decision", "--out", str(out)], client_factory=lambda: client
    )
    assert code == 0
    text = capsys.readouterr().out
    assert "daily_decision decision_action:" in text and "reference set, live mode" in text
    assert re.search(r"cost: \$0\.\d{4} \(from the ledger of this run\)", text)
    assert "cost: $0.0000" not in text  # the ledger priced the scripted usage
    recorded = json.loads((out / "recorded" / "decision.json").read_text(encoding="utf-8"))
    assert recorded["origin"] == "live" and len(recorded["answers"]) == 24
    assert (REFERENCE_DIR / "recorded" / "decision.json").read_text(encoding="utf-8") != json.dumps(
        recorded
    )
    # a second run into the same folder is refused: recordings are never written over
    assert run_live_eval.main(["--approved", "--out", str(out)], client_factory=boom) == 2


# --- the reference set and harness need the repository ---------------------------------------------
def test_the_default_set_path_does_not_depend_on_the_working_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    assert DEFAULT_SET_DIR.is_absolute() and (DEFAULT_SET_DIR / "decision.json").is_file()


async def test_a_missing_set_gives_the_clear_message(tmp_path: Path) -> None:
    with pytest.raises(
        ReferenceUnavailable, match=r"run from the repository root with PYTHONPATH=\."
    ):
        await replay_reference_set(tmp_path / "nowhere")


def test_a_missing_harness_gives_the_clear_message(monkeypatch: pytest.MonkeyPatch) -> None:
    import importlib

    def gone(name: str) -> object:
        raise ModuleNotFoundError(f"No module named {name!r}", name="tests")

    monkeypatch.setattr(importlib, "import_module", gone)
    with pytest.raises(
        ReferenceUnavailable, match=r"run from the repository root with PYTHONPATH=\."
    ):
        load_harness()


@pytest.mark.parametrize("script", [run_live_eval, run_live_pack])
def test_the_scripts_print_the_clear_message_and_stop_when_the_set_is_missing(
    script: Any, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    assert script.main(["--dry-run"], set_dir=tmp_path / "nowhere") == 2
    err = capsys.readouterr().err
    assert "refusing to run" in err and "PYTHONPATH=." in err


# --- run_live_pack -------------------------------------------------------------------------------
def test_the_live_pack_refuses_without_approval(capsys: pytest.CaptureFixture[str]) -> None:
    assert run_live_pack.main([], client_factory=boom) == 2
    err = capsys.readouterr().err
    assert "refusing to run" in err and "--approved" in err and "2 to 3" in err


def test_the_live_pack_dry_run_prints_every_section_and_the_total_cost(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert run_live_pack.main(["--dry-run"], client_factory=boom) == 0
    out = capsys.readouterr().out
    for effort in ("low", "medium"):
        assert f"daily_decision at {effort} effort over 10 calls" in out
        for turn in (1, 2, 3):
            assert f"chat at {effort} effort, turn {turn} of 3 over 5 sessions" in out
    assert "right action" in out and "before guards" in out and "after guards" in out
    assert "a month at 12 calls a day" in out and "a month at 20 calls a day" in out
    assert "mean output tokens" in out and "mean latency" in out and "cost per call" in out
    assert "mean time to first token" in out and "cost per turn" in out and "mean cache read" in out
    assert (
        "cache check skipped on the fake client: the second daily_decision call read the system block"
        in out
    )
    assert "A and R count" in out and "at least 512" in out
    assert "structured routes with one valid object: 10 of 10" in out
    assert "cache checks failed: 0 of 9" in out
    assert "total cost: $0.0000 (from the ledger of this run)" in out
    assert "%" not in out


# --- export_eval_cases ---------------------------------------------------------------------------
async def household_plant(
    h: Harness, *, confirmed: bool, confidence: float | None, photos: int = 2
) -> PlantId:
    plant = await h.arrange(Arrange(nickname="Monty"))
    await h.services.inventory.set_species(
        h.admin, plant, SpeciesKey("monstera deliciosa"), "Monstera deliciosa", confidence,
        confirmed=confirmed,
    )  # fmt: skip
    for n in range(photos):
        await h.picture(plant, SyntheticImage(pattern="stripes", seed=n + 1))
        h.clock.advance(timedelta(minutes=1))
    return plant


async def test_a_confirmed_plant_with_photos_becomes_a_valid_case(
    harness: Harness, tmp_path: Path
) -> None:
    plant = await household_plant(harness, confirmed=True, confidence=None)
    services = harness.services
    path = await export_eval_cases.export_plant(
        services.inventory,
        services.photos,
        plant,
        genus="monstera",
        owner_verified=False,
        out=tmp_path,
    )
    ref = load_set(tmp_path)  # the exported file is a case file of the set
    (case,) = ref.cases
    assert isinstance(case, IdentifyCase) and case.genus == "monstera"
    assert case.id == f"identify-household-{int(plant)}" and path.parent == tmp_path
    assert len(case.image_files) == 2
    for name in case.image_files:
        assert (tmp_path / "images" / name.split("/", 1)[1]).read_bytes()[:2] == b"\xff\xd8"


@pytest.mark.parametrize(
    ("confirmed", "confidence", "verified", "genus", "photos", "why"),
    [
        (False, None, False, "monstera", 2, "not confirmed"),
        (True, 0.9, False, "monstera", 2, "bot's own suggestion"),
        (True, None, False, "ficus", 2, "not genus ficus"),
        (True, None, False, "monstera", 0, "no photos"),
        (True, None, False, "", 2, "true genus"),
    ],
)
async def test_the_export_refuses_what_the_owner_has_not_confirmed(
    harness: Harness,
    tmp_path: Path,
    confirmed: bool,
    confidence: float | None,
    verified: bool,
    genus: str,
    photos: int,
    why: str,
) -> None:
    plant = await household_plant(
        harness, confirmed=confirmed, confidence=confidence, photos=photos
    )
    services = harness.services
    with pytest.raises(export_eval_cases.ExportRefused, match=why):
        await export_eval_cases.export_plant(
            services.inventory,
            services.photos,
            plant,
            genus=genus,
            owner_verified=verified,
            out=tmp_path,
        )
    assert not any(
        await asyncio.to_thread(lambda: list(tmp_path.iterdir()))
    )  # nothing written for a refused plant


async def test_a_bot_suggested_species_passes_only_with_the_owners_own_check(
    harness: Harness, tmp_path: Path
) -> None:
    plant = await household_plant(harness, confirmed=True, confidence=0.9)
    services = harness.services
    await export_eval_cases.export_plant(
        services.inventory,
        services.photos,
        plant,
        genus="monstera",
        owner_verified=True,
        out=tmp_path,
    )
    assert len(load_set(tmp_path).cases) == 1


async def test_an_unknown_plant_is_refused(harness: Harness, tmp_path: Path) -> None:
    services = harness.services
    with pytest.raises(export_eval_cases.ExportRefused, match="does not exist"):
        await export_eval_cases.export_plant(
            services.inventory, services.photos, PlantId(99), genus="monstera",
            owner_verified=True, out=tmp_path,
        )  # fmt: skip


# --- fetch_reference_images ----------------------------------------------------------------------
def test_the_image_fetcher_refuses_while_the_manifest_is_only_proposed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert fetch_reference_images.main([]) == 2
    err = capsys.readouterr().err
    assert "refusing to download" in err and "proposed" in err and "LICENCE.md" in err
    assert fetch_reference_images.refusal() is not None


@pytest.mark.parametrize("status", ["blocked", "proposed", "approved", "ready", "Adopted"])
def test_the_image_fetcher_accepts_only_the_adopted_status(tmp_path: Path, status: str) -> None:
    manifest = tmp_path / "manifest.toml"
    manifest.write_text(
        f'status = "{status}"\n' + FULL.replace("http://", "https://"), encoding="utf-8"
    )
    assert status in (fetch_reference_images.refusal(manifest) or "")
    manifest.write_text(
        'status = "adopted"\n' + FULL.replace("http://", "https://"), encoding="utf-8"
    )
    assert fetch_reference_images.refusal(manifest) is None  # complete and adopted: nothing refuses


@pytest.mark.parametrize(
    ("body", "why"),
    [
        ('status = "adopted"\n', "lists no image"),
        ('status = "adopted"\n[[image]]\nurl = "https://x.org/a.jpg"\ngenus = "ficus"\n', "author"),
        ('status = "adopted"\n' + FULL, "no https URL"),
        ('status = "adopted"\n' + FULL.replace('category = "Category:Ficus"\n', ""), "category"),
    ],
)
def test_the_image_fetcher_refuses_an_image_without_a_recorded_licence(
    tmp_path: Path, body: str, why: str
) -> None:
    manifest = tmp_path / "manifest.toml"
    manifest.write_text(body, encoding="utf-8")
    assert why in (fetch_reference_images.refusal(manifest) or "")


def test_the_committed_set_dir_is_the_one_the_scripts_default_to() -> None:
    assert SET_DIR == REFERENCE_DIR / "set"
