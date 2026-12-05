"""Fixtures for the demo seed tests: dummy settings, a temporary data directory, no network."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from plantnurse.config import Settings

SETTING_VARS = [
    "ENV",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_BOT_USERNAME",
    "ADMIN_USER_ID",
    "ANTHROPIC_API_KEY",
    "META_API_KEY",
    "PLANTNET_API_KEY",
    "DATA_DIR",
]
BOT_TOKEN = "123456789:" + "AbCdEfGhIj" * 3 + "AbCde"  # the shape of a real token, but dummy


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SETTING_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def make_settings(tmp_path: Path) -> Callable[..., Settings]:
    def make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "env": "test",
            "telegram_bot_token": BOT_TOKEN,
            "telegram_bot_username": "test_plant_bot",
            "admin_user_id": 100001,
            "anthropic_api_key": "sk-ant-api03-dummy-seed-test-key",
            "meta_api_key": "meta-dummy-seed-test-key",
            "data_dir": tmp_path / "data",
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)

    return make
