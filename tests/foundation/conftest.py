"""Fixtures for the foundation tests: no network, a temporary data directory, a manual clock."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from plantnurse.clock import ManualClock
from plantnurse.config import Settings

# 35 characters after the colon: the shape of a real bot token.
BOT_TOKEN = "123456789:" + "AbCdEfGhIj" * 3 + "AbCde"
META_KEY = "meta-dummy-key-0123456789"
START = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)

_SETTING_VARS = [
    "ENV",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_BOT_USERNAME",
    "ADMIN_USER_ID",
    "ANTHROPIC_API_KEY",
    "META_API_KEY",
    "PLANTNET_API_KEY",
    "DATA_DIR",
    "DEFAULT_TIME_ZONE",
    "WEB_HOST",
    "WEB_PORT",
    "APP_PORT",
    "PLANTNURSE_TAG",
    "PUBLIC_BASE_URL",
    "MINIAPP_URL",
    "WEBAPP_DIST_DIR",
    "TELEGRAM_OFFLINE",
    "LOG_LEVEL",
    "WEB_DEV_BYPASS",
    "TG_BUTTON_STYLES",
    "TG_MESSAGE_DRAFTS",
    "TG_RICH_MESSAGES",
]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _SETTING_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def make_settings(tmp_path: Path) -> Callable[..., Settings]:
    def make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "env": "test",
            "telegram_bot_token": BOT_TOKEN,
            "telegram_bot_username": "test_plant_bot",
            "admin_user_id": 100001,
            "anthropic_api_key": "sk-ant-api03-dummy",
            "meta_api_key": META_KEY,
            "data_dir": tmp_path / "data",
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)

    return make


@pytest.fixture
def settings(make_settings: Callable[..., Settings]) -> Settings:
    return make_settings()


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(START)


@pytest.fixture
def data_dir(settings: Settings) -> Iterator[Path]:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    yield settings.data_dir
