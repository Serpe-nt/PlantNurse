"""Fixtures for the deployment tests: no network, no Docker, a temporary data directory and dummy
secrets. Photo helpers write blobs the way the photo store does (file first, row second)."""

from __future__ import annotations

import hashlib
import io
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.migrate import upgrade_to_head

BOT_TOKEN = "123456789:" + "AbCdEfGhIj" * 3 + "AbCde"  # the shape of a real token, but dummy
ANTHROPIC_KEY = "sk-ant-api03-dummy-deploy-test-key"
META_KEY = "meta-dummy-deploy-test-key"
START = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parents[2]

SETTING_VARS = [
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
            "anthropic_api_key": ANTHROPIC_KEY,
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
def live(settings: Settings, clock: ManualClock) -> Settings:
    """A migrated database in WAL mode under a temporary data directory."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    upgrade_to_head(settings, clock)
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    finally:
        conn.close()
    return settings


def png_bytes(seed: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (seed % 256, (seed // 256) % 256, 7)).save(buffer, "PNG")
    return buffer.getvalue()


def write_blob(settings: Settings, seed: int) -> tuple[str, Path]:
    """Write an original the way the photo store does: named by its hash, atomically."""
    data = png_bytes(seed)
    digest = hashlib.sha256(data).hexdigest()
    path = settings.photos_dir / digest[:2] / f"{digest}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = settings.data_dir / "tmp"  # outside photos/: the backup lists photos/ while we write
    scratch.mkdir(exist_ok=True)
    temporary = scratch / f"{digest}.part"
    temporary.write_bytes(data)
    temporary.chmod(0o600)  # a hard link shares its inode's mode, so the store must write 600
    temporary.rename(path)
    return digest, path


def insert_row(conn: sqlite3.Connection, digest: str, size: int = 100) -> None:
    conn.execute(
        "INSERT INTO photo_blobs (hash, media_type, width, height, byte_size, created_at) "
        "VALUES (?, 'image/png', 8, 8, ?, '2026-12-02 12:00:00')",
        (digest, size),
    )


def add_photo(settings: Settings, seed: int) -> str:
    """File first, then the row in its own committed transaction."""
    digest, _ = write_blob(settings, seed)
    conn = sqlite3.connect(settings.db_path, timeout=30)
    try:
        insert_row(conn, digest)
        conn.commit()
    finally:
        conn.close()
    return digest


def add_derived(settings: Settings, seed: int) -> Path:
    digest = hashlib.sha256(b"derived-%d" % seed).hexdigest()
    path = settings.photos_dir / "derived" / digest[:2] / f"{digest}.jpg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"thumbnail " + digest.encode())
    return path
