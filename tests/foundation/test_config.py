from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from datetime import time, timedelta
from pathlib import Path

import pytest

from plantnurse.config import DEFAULTS, HOUSEHOLD_DEFAULTS, Settings, SettingsError

from .conftest import BOT_TOKEN, META_KEY

ROOT = Path(__file__).resolve().parents[2]


def test_missing_token_names_the_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "x")
    monkeypatch.setenv("ADMIN_USER_ID", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    with pytest.raises(SettingsError, match="TELEGRAM_BOT_TOKEN"):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    ("field", "variable", "value"),
    [
        ("telegram_bot_token", "TELEGRAM_BOT_TOKEN", ""),
        ("telegram_bot_token", "TELEGRAM_BOT_TOKEN", "   "),
        ("anthropic_api_key", "ANTHROPIC_API_KEY", ""),
        ("anthropic_api_key", "ANTHROPIC_API_KEY", " \t"),
        ("telegram_bot_username", "TELEGRAM_BOT_USERNAME", "@plant_bot"),
        ("telegram_bot_username", "TELEGRAM_BOT_USERNAME", "plant bot"),
        ("telegram_bot_username", "TELEGRAM_BOT_USERNAME", "plant_bot\n"),
    ],
)
def test_blank_secrets_and_a_malformed_username_fail_naming_only_the_variable(
    make_settings: Callable[..., Settings], field: str, variable: str, value: str
) -> None:
    with pytest.raises(SettingsError) as info:
        make_settings(**{field: value})
    assert variable in str(info.value)
    assert value.strip() == "" or value.strip() not in str(info.value)


def test_malformed_admin_id_fails_without_echoing_the_value(
    make_settings: Callable[..., Settings],
) -> None:
    with pytest.raises(SettingsError) as info:
        make_settings(admin_user_id="abc")
    assert "ADMIN_USER_ID" in str(info.value)
    assert "abc" not in str(info.value)
    with pytest.raises(SettingsError, match="ADMIN_USER_ID"):
        make_settings(admin_user_id=0)


def test_env_defaults_to_production_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "TELEGRAM_BOT_USERNAME": "x",
        "ADMIN_USER_ID": "5",
        "ANTHROPIC_API_KEY": "k",
    }.items():
        monkeypatch.setenv(name, value)
    assert Settings(_env_file=None).env == "production"


def test_env_example_loads_and_says_production(monkeypatch: pytest.MonkeyPatch) -> None:
    text = (ROOT / ".env.example").read_text()
    assert "ENV=production" in text.splitlines()
    settings = Settings(_env_file=ROOT / ".env.example")
    assert settings.env == "production"
    assert not settings.has_meta_key and not settings.has_plantnet_key
    names = {line.split("=", 1)[0] for line in text.splitlines() if "=" in line}
    assert {n.upper() for n in Settings.model_fields} <= names  # every variable is listed


def test_repr_hides_secrets(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()
    shown = repr(settings) + str(settings)
    for secret in (BOT_TOKEN, META_KEY, "sk-ant-api03-dummy"):
        assert secret not in shown
    assert settings.has_meta_key


def test_derived_paths_and_miniapp_url(make_settings: Callable[..., Settings]) -> None:
    s = make_settings(data_dir="/srv/d", public_base_url="https://example.org/")
    assert s.db_path == Path("/srv/d/plantnurse.sqlite3")
    assert s.lock_path == Path("/srv/d/plantnurse.lock")
    assert s.photos_dir == Path("/srv/d/photos")
    assert s.render_dir == Path("/srv/d/render")
    assert s.art_dir == Path("/srv/d/art")
    assert s.backups_dir == Path("/srv/d/backups")
    assert s.webapp_dir == Path("/srv/d/webapp")
    assert s.miniapp_url == "https://example.org/app/"
    assert make_settings(miniapp_url="https://x.org/m").miniapp_url == "https://x.org/m/"


def test_a_blank_optional_key_counts_as_unset(make_settings: Callable[..., Settings]) -> None:
    s = make_settings(meta_api_key="   ", plantnet_api_key=" \t")
    assert not s.has_meta_key and not s.has_plantnet_key
    assert make_settings(meta_api_key="k").has_meta_key


@pytest.mark.parametrize("url", ["https://", "https:///app", "http://example.org", "example.org"])
def test_a_public_url_needs_https_and_a_host(
    make_settings: Callable[..., Settings], url: str
) -> None:
    with pytest.raises(SettingsError):
        make_settings(public_base_url=url)


def test_variable_defaults(make_settings: Callable[..., Settings]) -> None:
    s = make_settings()
    assert (s.web_host, s.web_port, s.app_port) == ("0.0.0.0", 8080, 8087)
    assert s.public_base_url == "https://plantnurse.built2spark.com"
    assert s.telegram_offline is False
    assert s.log_level == "INFO"
    assert (s.tg_button_styles, s.tg_message_drafts, s.tg_rich_messages) == (True, True, False)
    assert s.default_time_zone == "UTC"


def test_household_defaults() -> None:
    h = HOUSEHOLD_DEFAULTS
    assert h.care_round_time == time(8, 0)
    assert h.evening_reminder_time == time(19, 0)
    assert (h.quiet_hours_start, h.quiet_hours_end) == (time(22, 0), time(7, 0))
    assert h.routine_cutoff_time == time(20, 0)
    assert h.evaluation_time == time(6, 0)
    assert h.preferred_care_days == ()
    assert h.quiet_week_note_on is True
    assert h.plantnet_on is False and h.art_on is False
    assert h.spend_soft_threshold_usd is None


def hours(n: int) -> timedelta:
    return timedelta(hours=n)


def minutes(n: int) -> timedelta:
    return timedelta(minutes=n)


def days(n: int) -> timedelta:
    return timedelta(days=n)


def test_defaults_table() -> None:
    d = DEFAULTS
    assert d.reminder_gap == hours(3)
    assert d.escalate_after == days(2)
    assert d.no_recipient_notice_after == hours(48)
    assert d.undo_window == minutes(10)
    assert d.claim_ttl == hours(2)
    assert dict(d.snooze_allowance_days) == {
        "drought_tolerant": 3,
        "average": 1,
        "moisture_loving": 0,
    }
    assert (d.ready_reading_fresh, d.veto_window, d.no_water_after_watering) == (
        hours(24),
        hours(24),
        hours(12),
    )
    assert (d.calibration_cycles, d.calibration_extra_checks_per_cycle) == (3, 1)
    assert d.calibration_checks_per_day == 5
    assert dict(d.chore_windows_days) == {
        "rotate": (-7, 7),
        "clean_leaves": (-7, 7),
        "feed": (-3, 7),
        "pest_check": (-5, 5),
        "repot_check": (-14, 14),
        "intake_question": (0, 14),
    }
    assert (d.upgrade_clean_period, d.stall_after, d.stall_after_dark) == (
        days(14),
        days(28),
        days(56),
    )
    assert d.dark_month_fraction == 0.4
    assert (d.frost_margin_c, d.frost_warn_within, d.frost_urgent_within) == (
        2.0,
        hours(36),
        hours(12),
    )
    assert (d.heat_temp_c, d.heat_dni_wm2, d.gust_kmh) == (30.0, 600, 60)
    assert (d.heating_season_mean_c, d.heating_season_days, d.rain_event_mm) == (12.0, 5, 2.0)
    assert (d.initdata_max_age, d.initdata_future_skew) == (hours(24), minutes(5))
    assert d.callback_throttle == timedelta(seconds=1)
    assert (d.miniapp_requests_per_10s, d.miniapp_writes_per_10s) == (30, 5)
    assert d.miniapp_failed_auth_per_min == 30
    assert (d.delivery_timeout, d.delivery_retries) == (timedelta(seconds=10), 1)
    assert d.nudge_retry_delay == timedelta(seconds=60)
    assert (d.alert_open_days, d.soil_walk_threshold) == (3, 5)
    assert d.render_coalesce == timedelta(seconds=1)
    assert (d.outbox_attempts, d.tick_seconds) == (5, 30)
    assert d.outbox_handler_timeout == minutes(30)
    assert d.heartbeat_max_age == timedelta(seconds=120)
    assert d.nav_screen_delete_under == hours(47)
    assert (d.ai_max_tokens, d.ai_max_tokens_long) == (16_000, 32_000)
    assert d.ai_session_idle == minutes(30)
    assert (d.ai_summary_tokens, d.ai_dossier_tokens, d.ai_decision_concurrency) == (250, 900, 4)
    assert d.reevaluation_collapse == minutes(30)
    assert (d.art_image_cap, d.backup_retention_days) == (500, 14)
    assert d.invite_ttl == hours(48)
    assert (d.adder_edit_window, d.photo_delete_window, d.unlinked_photo_ttl) == (
        hours(24),
        hours(24),
        hours(48),
    )
    assert d.quiet_week_days == 7
    assert dict(d.light_class_thresholds) == {
        "low_light": (0.5, 1.5),
        "medium": (1.0, 3.0),
        "bright_indirect": (2.0, 5.0),
        "some_direct_sun": (4.0, 8.0),
        "full_sun": (8.0, 15.0),
    }
    assert d.very_bright_factor == 3.0


def test_config_imports_nothing_from_domain() -> None:
    source = (ROOT / "src/plantnurse/config.py").read_text()
    assert "from plantnurse.domain" not in source and "import plantnurse.domain" not in source


def test_dev_only_refuses_outside_dev(tmp_path: Path) -> None:
    env = {
        "PATH": "/usr/bin:/bin",
        "ENV": "production",
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "TELEGRAM_BOT_USERNAME": "x",
        "ADMIN_USER_ID": "7",
        "ANTHROPIC_API_KEY": "k",
        "DATA_DIR": str(tmp_path),
    }
    done = subprocess.run(
        [sys.executable, "-m", "plantnurse", "--dev-only"],
        env=env,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 2
    assert "make run is for ENV=dev only" in done.stderr
