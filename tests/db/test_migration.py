"""Migrations: upgrade creates every table, downgrade removes them, models and migration agree."""

from __future__ import annotations

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.migrate import migration_status, upgrade_to_head
from plantnurse.db.models import Base
from plantnurse.domain.tables import TABLE_OWNERS


def application_tables(settings: Settings) -> set[str]:
    sync = create_engine(f"sqlite:///{settings.db_path}")
    try:
        return set(inspect(sync).get_table_names()) - {"alembic_version"}
    finally:
        sync.dispose()


def test_upgrade_creates_every_owned_table(settings: Settings, clock: ManualClock) -> None:
    upgrade_to_head(settings, clock)
    assert application_tables(settings) == set(TABLE_OWNERS)
    assert migration_status(settings).at_head


def test_downgrade_leaves_no_tables_and_upgrade_again_works(
    settings: Settings, clock: ManualClock, alembic_config: Config
) -> None:
    upgrade_to_head(settings, clock)
    command.downgrade(alembic_config, "base")
    assert application_tables(settings) == set()
    command.upgrade(alembic_config, "head")
    assert application_tables(settings) == set(TABLE_OWNERS)


def test_autogenerate_finds_no_difference(settings: Settings, clock: ManualClock) -> None:
    upgrade_to_head(settings, clock)
    sync = create_engine(f"sqlite:///{settings.db_path}")
    try:
        with sync.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []
    finally:
        sync.dispose()
