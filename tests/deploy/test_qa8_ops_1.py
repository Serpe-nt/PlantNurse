"""QA8 ops batch 1: runbook rollback and off-site snippets, ai_report refusals, doctor redirect output."""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from scripts import ai_report, doctor

from plantnurse.config import Settings

from .conftest import ROOT

RUNBOOK = (ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8")


def test_rollback_failed_folder_name_is_unique_per_run() -> None:
    assert (
        "FAILED=data.failed-$(date +%Y%m%d-%H%M%S)" in RUNBOOK
    )  # a same-day second rollback must not nest


def test_offsite_picks_newest_folder_with_a_manifest(tmp_path: Path) -> None:
    block = next(b for b in re.findall(r"```\n(.*?)```", RUNBOOK, re.S) if "latest=$(" in b)
    lines = [ln for ln in block.splitlines() if ln.startswith(("latest=", "[ -n"))]
    backups = tmp_path / "data" / "backups"
    for name, complete in (
        ("20261201T033000Z", True),
        ("20261202T033000Z", True),
        ("20261203T033000Z", False),
    ):
        (backups / name).mkdir(parents=True)
        if complete:
            (backups / name / "manifest.json").write_text("{}")
    # no sudo in the test: run the same script with sudo stripped
    script = "\n".join(ln.replace("sudo ", "") for ln in lines) + '\necho "got=$latest"'
    out = subprocess.run(
        ["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=True
    ).stdout
    assert "got=20261202T033000Z" in out  # the newer folder has no manifest: skipped
    (backups / "20261201T033000Z" / "manifest.json").unlink()
    (backups / "20261202T033000Z" / "manifest.json").unlink()
    out = subprocess.run(
        ["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=True
    ).stdout
    assert "STOP" in out and out.rstrip().endswith("got=")


def test_ai_report_without_database_refuses_and_writes_nothing(
    make_settings: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    settings = make_settings()
    settings.data_dir.mkdir(parents=True)
    assert ai_report.main(["--from", "2026-12-01", "--to", "2026-12-31"], settings=settings) == 2
    assert "no database yet" in capsys.readouterr().err
    assert not settings.db_path.exists()
    # a missing data dir is refused the same way
    missing = make_settings(data_dir=settings.data_dir / "nope")
    assert ai_report.main(["--from", "2026-12-01", "--to", "2026-12-31"], settings=missing) == 2


def test_ai_report_unknown_zone_exits_2(
    make_settings: Callable[..., Settings], capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as info:
        ai_report.main(
            ["--from", "2026-12-01", "--to", "2026-12-31", "--zone", "Mars/Olympus"],
            settings=make_settings(),
        )
    assert info.value.code == 2
    assert "unknown time zone" in capsys.readouterr().err


def test_doctor_redirect_never_prints_userinfo_or_path(
    make_settings: Callable[..., Settings], monkeypatch: pytest.MonkeyPatch
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            302, headers={"location": "https://bot:hunter2PASS@evil.example.test/secret-path?x=1"}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    d = doctor.Doctor(client, dict(os.environ))
    d.settings = make_settings(miniapp_url="https://app.example.test/")
    detail = d.public_url().detail
    assert "evil.example.test" in detail
    assert "hunter2PASS" not in detail and "secret-path" not in detail
