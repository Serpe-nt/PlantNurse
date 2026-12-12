"""Migrations: upgrade creates every table, downgrade removes them, models and migration agree."""

from __future__ import annotations

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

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


def test_plant_sizes_migration_keeps_existing_plants_up_and_down(
    settings: Settings, clock: ManualClock, alembic_config: Config
) -> None:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    command.upgrade(alembic_config, "0002_schema")
    sync = create_engine(f"sqlite:///{settings.db_path}")
    try:
        with sync.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (id, telegram_user_id, display_name, role, joined_at) VALUES (1, 7, 'A', 'admin', 'x')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO plants (id, nickname, pot_diameter_cm, added_by, added_at) VALUES (5, 'Fern', 18.0, 1, 'x')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO plant_facts (plant_id, fact, state, updated_at) VALUES (5, 'pot', 'answered', 'x')"
                )
            )
        columns = {c["name"] for c in inspect(sync).get_columns("plants")}
        assert not {"pot_height_cm", "plant_height_cm"} & columns

        command.upgrade(alembic_config, "head")
        sync.dispose()
        with sync.begin() as connection:
            row = connection.execute(
                text("SELECT nickname, pot_diameter_cm, pot_height_cm, plant_height_cm FROM plants")
            ).one()
            assert tuple(row) == ("Fern", 18.0, None, None)  # unknown stays unknown
            connection.execute(text("UPDATE plants SET pot_height_cm = 16, plant_height_cm = 80"))
        assert migration_status(settings).at_head

        command.downgrade(alembic_config, "0002_schema")
        sync.dispose()
        with sync.begin() as connection:
            columns = {c["name"] for c in inspect(connection).get_columns("plants")}
            assert not {"pot_height_cm", "plant_height_cm"} & columns
            nickname, diameter = connection.execute(
                text("SELECT nickname, pot_diameter_cm FROM plants")
            ).one()
            assert (nickname, diameter) == ("Fern", 18.0)
            # the downgrade must not cascade away rows that name the plant
            assert connection.execute(text("SELECT count(*) FROM plant_facts")).scalar_one() == 1
    finally:
        sync.dispose()


def test_autogenerate_finds_no_difference(settings: Settings, clock: ManualClock) -> None:
    upgrade_to_head(settings, clock)
    sync = create_engine(f"sqlite:///{settings.db_path}")
    try:
        with sync.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            assert compare_metadata(context, Base.metadata) == []
    finally:
        sync.dispose()
