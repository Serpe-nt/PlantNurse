"""Acceptance 7 and 8 (and the image fetcher): the export script, the live eval and the live pack refuse without
their approval, run end to end in dry-run on the fake client, and are never run live by a test."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import httpx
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
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    manifest = tmp_path / "manifest.toml"
    manifest.write_text(
        'status = "proposed"\nreason = "waiting"\n' + FULL.replace("http://", "https://"),
        encoding="utf-8",
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200)

    code = fetch_reference_images.main(
        ["--manifest", str(manifest), "--target", str(tmp_path / "out")],
        transport=httpx.MockTransport(handler),
    )
    err = capsys.readouterr().err
    assert code == 2 and seen == []  # no request is made
    assert "refusing to download" in err and "proposed" in err and "LICENCE.md" in err


def test_the_committed_manifest_is_adopted_and_complete() -> None:
    assert fetch_reference_images.refusal() is None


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


# --- the downloader (a mock transport: no network) -----------------------------------------------
def adopted_manifest(tmp_path: Path, *files: str) -> Path:
    body = 'status = "adopted"\n'
    for name in files:
        body += (
            "[[image]]\n"
            f'page_url = "https://commons.wikimedia.org/wiki/File:{name}"\n'
            f'url = "https://upload.wikimedia.org/wikipedia/commons/a/ab/{name}?utm_source=x&utm_campaign=y"\n'
            'genus = "ficus"\nauthor = "A"\nlicence = "CC0"\n'
            'licence_url = "https://creativecommons.org/publicdomain/zero/1.0/"\n'
            'category = "Category:Ficus"\n'
        )
    path = tmp_path / "manifest.toml"
    path.write_text(body, encoding="utf-8")
    return path


class Server:
    """A mock Commons: the API answers a thumbnail URL per title, the upload host answers by file name. A value of
    `answers` may be a list: its responses are given one per request, the last one repeating."""

    def __init__(
        self,
        answers: dict[str, httpx.Response | list[httpx.Response]],
        *,
        api: list[httpx.Response] | None = None,
        narrow: frozenset[str] = frozenset(),
        unknown: frozenset[str] = frozenset(),
        thumb_host: str = "https://thumb.wikimedia.org",
    ) -> None:
        self.thumb_host = thumb_host
        self.answers, self.api, self.narrow, self.unknown = (
            answers,
            list(api or []),
            narrow,
            unknown,
        )
        self.seen: list[httpx.Request] = []

    def listing(self, request: httpx.Request) -> httpx.Response:
        pages = []
        for title in request.url.params["titles"].split("|"):
            name = title.removeprefix("File:")
            if name in self.unknown:
                pages.append({"title": title, "missing": True})
                continue
            quoted = quote(name.replace(" ", "_"))
            original = f"https://upload.wikimedia.org/wikipedia/commons/a/ab/{quoted}"
            thumb = f"{self.thumb_host}/wikipedia/commons/thumb/a/ab/{quoted}/1920px-{quoted}"
            pages.append(
                {
                    "title": title,
                    "imageinfo": [
                        {"url": original, "thumburl": original if name in self.narrow else thumb}
                    ],
                }
            )
        return httpx.Response(200, json={"query": {"pages": pages}})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        if request.url.host == "commons.wikimedia.org":
            return self.api.pop(0) if self.api else self.listing(request)
        name = (
            unquote(request.url.path.rsplit("/", 1)[-1]).removeprefix("1920px-").replace("_", " ")
        )
        answer = self.answers.get(name, httpx.Response(404))
        if isinstance(answer, list):
            return answer.pop(0) if len(answer) > 1 else answer[0]
        return answer

    @property
    def api_calls(self) -> list[httpx.Request]:
        return [r for r in self.seen if r.url.host == "commons.wikimedia.org"]

    @property
    def hosts(self) -> list[str]:
        return [r.url.host for r in self.seen]

    @property
    def downloads(self) -> list[httpx.Request]:
        return [
            r for r in self.seen if r.url.host in {"upload.wikimedia.org", "thumb.wikimedia.org"}
        ]


JPEG = {"content-type": "image/jpeg"}


def run_fetch(manifest: Path, target: Path, server: Server) -> tuple[int, list[float]]:
    pauses: list[float] = []
    code = fetch_reference_images.main(
        ["--manifest", str(manifest), "--target", str(target)],
        transport=httpx.MockTransport(server),
        sleep=pauses.append,
    )
    return code, pauses


def test_the_downloader_writes_each_file_by_genus_and_plain_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg", "B%20c.jpg")
    server = Server(
        {
            "A.jpg": httpx.Response(200, content=b"\xff\xd8a", headers=JPEG),
            "B c.jpg": httpx.Response(
                200, content=b"\x89PNGb", headers={"content-type": "image/png"}
            ),
        }
    )
    code, pauses = run_fetch(manifest, tmp_path / "out", server)
    assert code == 0
    assert (tmp_path / "out" / "ficus" / "A.jpg").read_bytes() == b"\xff\xd8a"
    assert (tmp_path / "out" / "ficus" / "B c.jpg").read_bytes() == b"\x89PNGb"
    assert not list((tmp_path / "out").rglob("*.part"))
    assert pauses == [
        fetch_reference_images.PAUSE_S
    ]  # a pause between the two requests, none before the first
    assert {r.headers["user-agent"] for r in server.seen} == {"PlantNurse-reference-builder/1.0"}
    assert "fetched 2, already present 0, failed 0" in capsys.readouterr().out


def test_a_file_already_present_is_skipped_without_a_request(tmp_path: Path) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    target = tmp_path / "out"
    (target / "ficus").mkdir(parents=True)
    (target / "ficus" / "A.jpg").write_bytes(b"old")
    server = Server({})
    assert run_fetch(manifest, target, server) == (0, [])
    assert (
        server.seen == [] and (target / "ficus" / "A.jpg").read_bytes() == b"old"
    )  # not even the API


@pytest.mark.parametrize(
    ("response", "why"),
    [
        (
            httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}),
            "not image/jpeg or image/png",
        ),
        (httpx.Response(200, content=b"x"), "content type missing"),
        (
            httpx.Response(
                200, content=b"x", headers={**JPEG, "content-length": str(25 * 1024 * 1024 + 1)}
            ),
            "byte limit",
        ),
        (httpx.Response(404), "404"),
        (httpx.Response(500), "500"),
    ],
)
def test_a_bad_response_is_reported_and_the_run_carries_on_and_exits_non_zero(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    response: httpx.Response,
    why: str,
) -> None:
    manifest = adopted_manifest(tmp_path, "Bad.jpg", "Good.jpg")
    server = Server(
        {"Bad.jpg": response, "Good.jpg": httpx.Response(200, content=b"ok", headers=JPEG)}
    )
    code, _ = run_fetch(manifest, tmp_path / "out", server)
    captured = capsys.readouterr()
    assert code == 1
    assert "FAILED Bad.jpg" in captured.err and why in captured.err
    assert (tmp_path / "out" / "ficus" / "Good.jpg").is_file()  # it carried on
    assert not (tmp_path / "out" / "ficus" / "Bad.jpg").exists()
    assert "fetched 1, already present 0, failed 1" in captured.out


def test_a_body_over_the_limit_without_a_declared_length_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(fetch_reference_images, "MAX_BYTES", 10)
    manifest = adopted_manifest(tmp_path, "Big.jpg")
    server = Server({"Big.jpg": httpx.Response(200, content=b"x" * 11, headers=JPEG)})
    code, _ = run_fetch(manifest, tmp_path / "out", server)
    assert code == 1 and "over the 10 byte limit" in capsys.readouterr().err
    assert not (tmp_path / "out" / "ficus" / "Big.jpg").exists()


def test_a_connection_error_is_reported_like_any_other_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    manifest = adopted_manifest(tmp_path, "A.jpg")
    code = fetch_reference_images.main(
        ["--manifest", str(manifest), "--target", str(tmp_path / "out")],
        transport=httpx.MockTransport(broken),
        sleep=lambda _: None,
    )
    assert code == 1 and "FAILED A.jpg: thumbnail lookup: ConnectError" in capsys.readouterr().err


def test_a_name_that_could_leave_the_folder_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = adopted_manifest(tmp_path, "..%2F..%2Fevil.jpg")
    server = Server({})
    code, _ = run_fetch(manifest, tmp_path / "out", server)
    assert (
        code == 1 and "unsafe genus or file name" in capsys.readouterr().err and server.seen == []
    )


# --- thumbnails and the 429 ----------------------------------------------------------------------
def test_one_api_call_names_the_thumbnails_and_the_file_keeps_its_original_name(
    tmp_path: Path,
) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg", "B%20c.jpg")
    server = Server(
        {
            "A.jpg": httpx.Response(200, content=b"a", headers=JPEG),
            "B c.jpg": httpx.Response(200, content=b"b", headers=JPEG),
        }
    )
    assert run_fetch(manifest, tmp_path / "out", server)[0] == 0
    (call,) = server.api_calls  # both titles in one call
    params = call.url.params
    assert (params["prop"], params["iiprop"], params["iiurlwidth"]) == ("imageinfo", "url", "1920")
    assert params["titles"] == "File:A.jpg|File:B c.jpg"
    assert fetch_reference_images.THUMB_WIDTH == 1920  # a standard step, at most 2560
    paths = [r.url.path for r in server.downloads]
    assert all("/thumb/" in p and "/1920px-" in p for p in paths) and not any(
        "utm_" in str(r.url) for r in server.downloads
    )
    assert sorted(p.name for p in (tmp_path / "out" / "ficus").iterdir()) == [
        "A.jpg",
        "B c.jpg",
    ]  # the original names


def test_a_file_narrower_than_the_width_is_fetched_at_its_original_url(tmp_path: Path) -> None:
    manifest = adopted_manifest(tmp_path, "Small.jpg")
    server = Server(
        {"Small.jpg": httpx.Response(200, content=b"s", headers=JPEG)},
        narrow=frozenset({"Small.jpg"}),
    )
    assert run_fetch(manifest, tmp_path / "out", server)[0] == 0
    assert "/thumb/" not in server.downloads[0].url.path
    assert (tmp_path / "out" / "ficus" / "Small.jpg").read_bytes() == b"s"


def test_a_title_the_api_does_not_know_is_a_failure_and_the_rest_goes_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = adopted_manifest(tmp_path, "Gone.jpg", "Here.jpg")
    server = Server(
        {"Here.jpg": httpx.Response(200, content=b"h", headers=JPEG)},
        unknown=frozenset({"Gone.jpg"}),
    )
    code, _ = run_fetch(manifest, tmp_path / "out", server)
    assert (
        code == 1
        and "FAILED Gone.jpg: ValueError: the Commons API returned no image"
        in capsys.readouterr().err
    )
    assert (tmp_path / "out" / "ficus" / "Here.jpg").is_file()


def test_titles_go_to_the_api_fifty_at_a_time(tmp_path: Path) -> None:
    names = [f"F{n}.jpg" for n in range(120)]
    manifest = adopted_manifest(tmp_path, *names)
    server = Server({n: httpx.Response(200, content=b"x", headers=JPEG) for n in names})
    assert run_fetch(manifest, tmp_path / "out", server)[0] == 0
    assert [len(r.url.params["titles"].split("|")) for r in server.api_calls] == [50, 50, 20]


def test_a_429_with_retry_after_waits_that_long_then_succeeds(tmp_path: Path) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    busy = httpx.Response(429, headers={"retry-after": "7"})
    server = Server({"A.jpg": [busy, httpx.Response(200, content=b"a", headers=JPEG)]})
    code, waits = run_fetch(manifest, tmp_path / "out", server)
    assert code == 0 and waits == [7.0]
    assert (
        len(server.downloads) == 2 and (tmp_path / "out" / "ficus" / "A.jpg").read_bytes() == b"a"
    )


def test_a_429_on_the_api_call_is_retried_too(tmp_path: Path) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    server = Server(
        {"A.jpg": httpx.Response(200, content=b"a", headers=JPEG)},
        api=[httpx.Response(429, headers={"retry-after": "3"})],
    )
    code, waits = run_fetch(manifest, tmp_path / "out", server)
    assert code == 0 and waits == [3.0] and len(server.api_calls) == 2


def test_a_429_without_retry_after_backs_off_exponentially_to_a_cap_then_gives_up(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(fetch_reference_images, "BACKOFF_CAP_S", 5.0)
    manifest = adopted_manifest(tmp_path, "A.jpg")
    server = Server({"A.jpg": httpx.Response(429)})
    code, waits = run_fetch(manifest, tmp_path / "out", server)
    assert waits == [2.0, 4.0, 5.0, 5.0]  # doubling, capped; four retries after the first try
    assert len(server.downloads) == fetch_reference_images.RETRIES + 1
    assert code == 1 and "still rate limited after 4 retries" in capsys.readouterr().err
    assert not (tmp_path / "out" / "ficus" / "A.jpg").exists()


def test_a_huge_retry_after_is_capped(tmp_path: Path) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    busy = httpx.Response(429, headers={"retry-after": "86400"})
    server = Server({"A.jpg": [busy, httpx.Response(200, content=b"a", headers=JPEG)]})
    assert run_fetch(manifest, tmp_path / "out", server)[1] == [
        fetch_reference_images.RETRY_AFTER_CAP_S
    ]


def test_thumbnails_come_from_thumb_wikimedia_org_and_no_other_host_is_followed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    ok_manifest = adopted_manifest(tmp_path, "A.jpg")
    server = Server({"A.jpg": httpx.Response(200, content=b"a", headers=JPEG)})
    assert run_fetch(ok_manifest, tmp_path / "out", server)[0] == 0
    assert {r.url.host for r in server.downloads} == {"thumb.wikimedia.org"}
    for bad in (
        "https://evil.example",
        "http://thumb.wikimedia.org",
        "https://thumb.wikimedia.org.evil.example",
    ):
        server = Server({"A.jpg": httpx.Response(200, content=b"a", headers=JPEG)}, thumb_host=bad)
        code, _ = run_fetch(ok_manifest, tmp_path / bad.replace("/", "_"), server)
        assert code == 1 and "unexpected thumbnail host" in capsys.readouterr().err
        assert server.downloads == []


# --- redirects stay on the image hosts; a bad Retry-After is not a wait ---------------------------
def test_a_redirect_off_the_allowed_hosts_is_refused_before_it_is_requested_and_nothing_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    away = httpx.Response(302, headers={"location": "https://evil.example/a.jpg"})
    server = Server({"A.jpg": away})
    code, _ = run_fetch(manifest, tmp_path / "out", server)
    assert code == 1 and "unexpected host in https://evil.example/a.jpg" in capsys.readouterr().err
    assert "evil.example" not in server.hosts  # never even asked
    assert not list((tmp_path / "out").rglob("*"))


@pytest.mark.parametrize(
    "target", ["http://thumb.wikimedia.org/a.jpg", "https://thumb.wikimedia.org@evil.example/a.jpg"]
)
def test_a_redirect_to_plain_http_or_through_user_info_is_refused(
    tmp_path: Path, target: str
) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    server = Server({"A.jpg": httpx.Response(302, headers={"location": target})})
    code, _ = run_fetch(manifest, tmp_path / "out", server)
    assert code == 1 and server.hosts.count("evil.example") == 0
    assert not list((tmp_path / "out").rglob("*.jpg"))


def test_a_redirect_between_the_two_allowed_hosts_still_works(tmp_path: Path) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    hop = httpx.Response(
        302,
        headers={
            "location": "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/A.jpg/1920px-A.jpg"
        },
    )
    server = Server(
        {"A.jpg": [hop, httpx.Response(200, content=b"a", headers=JPEG)]},
        thumb_host="https://upload.wikimedia.org",
    )
    assert run_fetch(manifest, tmp_path / "out", server)[0] == 0
    assert server.hosts[1:] == ["upload.wikimedia.org", "thumb.wikimedia.org"]
    assert (tmp_path / "out" / "ficus" / "A.jpg").read_bytes() == b"a"


@pytest.mark.parametrize(
    "header", ["-5", "nan", "inf", "-inf", "Wed, 21 Oct 2026 07:28:00 GMT", ""]
)
def test_a_negative_or_non_finite_retry_after_falls_back_to_the_backoff(
    tmp_path: Path, header: str
) -> None:
    manifest = adopted_manifest(tmp_path, "A.jpg")
    busy = httpx.Response(429, headers={"retry-after": header})
    server = Server({"A.jpg": [busy, httpx.Response(200, content=b"a", headers=JPEG)]})
    code, waits = run_fetch(manifest, tmp_path / "out", server)
    assert code == 0 and waits == [fetch_reference_images.BACKOFF_S]
