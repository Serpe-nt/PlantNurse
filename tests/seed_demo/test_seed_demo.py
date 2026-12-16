"""scripts/seed_demo.py against a temporary SQLite file: no network, no Claude client.

One seeded database is shared by the module (a seed takes ~12 s); the guard tests work on copies.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from scripts import seed_demo

from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.actor import member_actor
from tests.fakes import household
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.household import load_household

from .conftest import BOT_TOKEN

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)
MakeSettings = Callable[..., Settings]


def row_counts(settings: Settings) -> dict[str, int]:
    conn = sqlite3.connect(settings.db_path)
    try:
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        ]
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    finally:
        conn.close()


def scalar(settings: Settings, sql: str) -> Any:
    conn = sqlite3.connect(settings.db_path)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    import asyncio

    settings = Settings(
        _env_file=None,
        env="test",
        telegram_bot_token=BOT_TOKEN,
        telegram_bot_username="test_plant_bot",
        admin_user_id=100001,
        anthropic_api_key="sk-ant-api03-dummy-seed-test-key",
        meta_api_key="meta-dummy-seed-test-key",
        data_dir=tmp_path_factory.mktemp("seeded") / "data",
    )
    result = asyncio.run(seed_demo.seed(settings, NOW))
    assert result.seeded
    return settings


@pytest.fixture
def copy_of_seeded(seeded: Settings, make_settings: MakeSettings, tmp_path: Path) -> MakeSettings:
    """Settings for a copy of the seeded data directory, with any overrides."""
    target = tmp_path / "copy"
    shutil.copytree(seeded.data_dir, target)

    def make(**overrides: object) -> Settings:
        return make_settings(data_dir=target, **overrides)

    return make


def test_household_members_and_plants(seeded: Settings) -> None:
    assert scalar(seeded, "SELECT COUNT(*) FROM plants") == 12
    assert scalar(seeded, "SELECT COUNT(*) FROM users") == 2
    assert scalar(seeded, "SELECT COUNT(*) FROM rooms") == 3
    assert scalar(seeded, "SELECT COUNT(*) FROM package_state WHERE package='seed_demo'") == 1


def test_history_has_both_times_and_both_members(seeded: Settings) -> None:
    for table in ("care_events", "soil_readings"):
        assert scalar(seeded, f"SELECT COUNT(*) FROM {table} WHERE recorded_at < happened_at") == 0
    assert scalar(seeded, "SELECT COUNT(*) FROM care_events") > 25
    assert scalar(seeded, "SELECT COUNT(DISTINCT member_id) FROM care_events") == 2
    for table in ("care_events", "soil_readings"):
        assert scalar(seeded, f"SELECT COUNT(*) FROM {table} WHERE recorded_at > happened_at") > 0
    assert (
        scalar(
            seeded,
            "SELECT COUNT(*) FROM soil_readings WHERE member_id IS NULL OR recorded_by IS NULL",
        )
        == 0
    )
    assert scalar(seeded, "SELECT COUNT(*) FROM soil_readings") > 10
    oldest = str(scalar(seeded, "SELECT MIN(happened_at) FROM care_events"))
    assert oldest < (NOW - timedelta(days=11)).strftime("%Y-%m-%d")
    # recorded when the clock stood at that time, not all at once
    assert scalar(seeded, "SELECT COUNT(DISTINCT substr(recorded_at, 1, 10)) FROM care_events") >= 5


def test_readings_of_every_medium_kind(seeded: Settings) -> None:
    conn = sqlite3.connect(seeded.db_path)
    try:
        kinds = {r[0] for r in conn.execute("SELECT DISTINCT check_kind FROM soil_readings")}
    finally:
        conn.close()
    assert kinds == {"top_2cm", "finger_depth", "whole_pot", "bark_weight", "reservoir"}


def test_one_intake_watering_and_none_logged_for_that_plant(seeded: Settings) -> None:
    assert scalar(seeded, "SELECT COUNT(*) FROM care_events WHERE origin='intake'") == 1
    assert (
        scalar(
            seeded,
            "SELECT COUNT(*) FROM care_events c JOIN plants p ON p.id = c.plant_id "
            "WHERE p.nickname = 'Plant 9' AND c.origin != 'intake'",
        )
        == 0
    )


def test_diagnosis_follow_up_pest_protocol_and_risks(seeded: Settings) -> None:
    assert scalar(seeded, "SELECT COUNT(*) FROM diagnoses") == 1
    assert (
        scalar(
            seeded,
            "SELECT COUNT(*) FROM task_occurrences WHERE origin='diagnosis_follow_up' "
            "AND state='open'",
        )
        == 1
    )
    assert (
        scalar(
            seeded,
            "SELECT COUNT(*) FROM care_protocols WHERE kind='pest' AND state='active' "
            "AND pest_type='spider_mites'",
        )
        == 1
    )
    conn = sqlite3.connect(seeded.db_path)
    try:
        risks = {
            r[0] for r in conn.execute("SELECT kind FROM standing_risks WHERE closed_at IS NULL")
        }
    finally:
        conn.close()
    assert {"no_drainage", "pot_too_large"} <= risks


def test_twelve_photos_stored_once_each(seeded: Settings) -> None:
    assert scalar(seeded, "SELECT COUNT(*) FROM photo_attachments") == 12
    assert scalar(seeded, "SELECT COUNT(*) FROM photo_blobs") == 12


async def test_interrupted_seed_is_wiped_and_redone_on_the_next_run(
    make_settings: MakeSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = make_settings()
    real = household.seed_cycles
    calls = 0

    async def flaky(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 5:
            raise RuntimeError("simulated crash mid-history")
        await real(*args, **kwargs)

    monkeypatch.setattr("scripts.seed_demo.seed_cycles", flaky)
    with pytest.raises(RuntimeError):
        await seed_demo.seed(settings, NOW)
    monkeypatch.setattr("scripts.seed_demo.seed_cycles", real)
    assert scalar(settings, "SELECT COUNT(*) FROM plants") > 0  # half a seed is really there
    assert (await seed_demo.seed(settings, NOW)).seeded
    assert scalar(settings, "SELECT COUNT(*) FROM plants") == 12
    assert scalar(settings, "SELECT COUNT(*) FROM photo_attachments") == 12
    assert not (await seed_demo.seed(settings, NOW)).seeded  # and now it is a finished demo


async def test_second_run_changes_nothing(copy_of_seeded: MakeSettings) -> None:
    settings = copy_of_seeded()
    before = row_counts(settings)
    file_before = settings.db_path.read_bytes()
    again = await seed_demo.seed(settings, NOW + timedelta(days=3))
    assert not again.seeded
    assert row_counts(settings) == before
    assert settings.db_path.read_bytes() == file_before


async def test_refuses_a_database_with_plants_and_no_marker(copy_of_seeded: MakeSettings) -> None:
    settings = copy_of_seeded()
    conn = sqlite3.connect(settings.db_path)
    conn.execute("DELETE FROM package_state WHERE package='seed_demo'")
    conn.commit()
    conn.close()
    before = row_counts(settings)
    file_before = settings.db_path.read_bytes()
    with pytest.raises(seed_demo.SeedRefused, match="not a demo database"):
        await seed_demo.seed(settings, NOW)
    assert row_counts(settings) == before
    assert settings.db_path.read_bytes() == file_before


async def test_force_on_a_non_demo_database_still_cannot_load_over_rooms(
    copy_of_seeded: MakeSettings,
) -> None:
    settings = copy_of_seeded()
    conn = sqlite3.connect(settings.db_path)
    conn.execute("DELETE FROM package_state WHERE package='seed_demo'")
    conn.commit()
    conn.close()
    before = row_counts(settings)
    for _ in range(2):  # a forced run on real data is never marked, so never wiped
        with pytest.raises(seed_demo.SeedRefused, match="cannot be loaded"):
            await seed_demo.seed(settings, NOW, force=True)
        assert row_counts(settings) == before
    assert scalar(settings, "SELECT COUNT(*) FROM package_state WHERE package='seed_demo'") == 0


async def test_household_without_plants_is_never_marked_or_wiped(
    make_settings: MakeSettings,
) -> None:
    settings = make_settings()
    app = build_app(
        settings, ManualClock(NOW), None, FakeClaudeClient(), packages=seed_demo.PACKAGES
    )
    try:
        await app.prepare()
        services = seed_demo._bundle(app.container)
        admin = await services.users.admin()
        await load_household(services, member_actor(admin.id, admin.role), only=[])
        await app.container.events.drain()
    finally:
        await app.stop()
    before = row_counts(settings)
    assert before["rooms"] > 0
    for _ in range(2):  # the second run must refuse again, not delete what the first left
        with pytest.raises(seed_demo.SeedRefused, match="cannot be loaded"):
            await seed_demo.seed(settings, NOW)
        assert row_counts(settings) == before
    assert scalar(settings, "SELECT COUNT(*) FROM package_state WHERE package='seed_demo'") == 0


async def test_refuses_production_without_force_and_touches_nothing(
    make_settings: MakeSettings,
) -> None:
    settings = make_settings(env="production")
    with pytest.raises(seed_demo.SeedRefused, match="ENV=production"):
        await seed_demo.seed(settings, NOW)
    assert not settings.data_dir.exists()


async def test_production_with_force_gets_past_the_guard(copy_of_seeded: MakeSettings) -> None:
    result = await seed_demo.seed(copy_of_seeded(env="production"), NOW, force=True)
    assert not result.seeded  # the copy already holds the marker: nothing more to do


async def test_refuses_another_admin_even_with_force(make_settings: MakeSettings) -> None:
    settings = make_settings(admin_user_id=555)
    with pytest.raises(seed_demo.SeedRefused, match="ADMIN_USER_ID"):
        await seed_demo.seed(settings, NOW, force=True)
    assert not settings.data_dir.exists()


def test_cli_exit_codes(
    copy_of_seeded: MakeSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = copy_of_seeded()
    env = {
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "TELEGRAM_BOT_USERNAME": "test_plant_bot",
        "ADMIN_USER_ID": "100001",
        "ANTHROPIC_API_KEY": "sk-ant-api03-dummy-seed-test-key",
        "DATA_DIR": str(settings.data_dir),
        "ENV": "production",
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert seed_demo.main([]) == 1
    assert "ENV=production" in capsys.readouterr().err
    assert seed_demo.main(["--force"]) == 0
    assert "already seeded" in capsys.readouterr().out
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    assert seed_demo.main([]) == 2


def test_script_uses_no_sql() -> None:
    source = Path(seed_demo.__file__).read_text()
    for word in ("sqlalchemy", "sqlite3", ".execute(", "SELECT ", "INSERT "):
        assert word not in source


def test_documented_command_runs_from_the_repo_root(tmp_path: Path) -> None:
    root = Path(seed_demo.__file__).resolve().parents[1]
    env = {"PATH": os.environ["PATH"], "DATA_DIR": str(tmp_path / "data")}
    run = subprocess.run(
        [sys.executable, "scripts/seed_demo.py", "--help"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert run.returncode == 0, run.stderr
    assert "--force" in run.stdout
