"""Fixtures for the schema tests: a temporary SQLite file migrated to head, no network."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.engine import make_engine
from plantnurse.db.migrate import SCRIPT_LOCATION, upgrade_to_head

START = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        telegram_bot_token="123456789:" + "AbCdEfGhIj" * 3 + "AbCde",
        telegram_bot_username="test_plant_bot",
        admin_user_id=100001,
        anthropic_api_key="sk-ant-api03-dummy",
        data_dir=tmp_path / "data",
    )


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock(START)


@pytest.fixture
def alembic_config(settings: Settings) -> Config:
    config = Config()
    config.set_main_option("script_location", str(SCRIPT_LOCATION))
    config.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{settings.db_path}")
    return config


@pytest.fixture
def migrated(settings: Settings, clock: ManualClock) -> Settings:
    upgrade_to_head(settings, clock)
    return settings


@pytest.fixture
async def engine(migrated: Settings) -> AsyncIterator[AsyncEngine]:
    engine = make_engine(migrated.db_path)
    yield engine
    await engine.dispose()


@pytest.fixture(autouse=True)
def quiet_alembic() -> None:
    logging.getLogger("alembic").setLevel(logging.WARNING)


Add = Callable[..., Any]


@pytest.fixture
def add(engine: AsyncEngine) -> Add:
    """Insert rows in one committed transaction; ids are populated on the objects afterwards."""

    async def _add(*rows: Any) -> None:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            session.add_all(rows)
            await session.commit()

    return _add
