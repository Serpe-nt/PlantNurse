"""R7b: the dossier subscriber meets a refused rebuild: nothing raises and no dossier row is stored."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.models.ai import DossierRow
from plantnurse.db.models.services import PlantRow, UserRow
from plantnurse.domain.enums import Compass8, ObstructionPreset, Role, WindowSizePreset
from plantnurse.domain.events import NoteAddedEvent
from plantnurse.domain.ids import NoteId
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    NewPlant,
    Notes,
    Photos,
)
from plantnurse.events import emit
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.plugin_core import FakeWorld

NOW = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


async def test_a_refused_rebuild_in_the_subscriber_is_logged_and_stores_nothing(
    migrated_db: Settings,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    container = app.container
    try:
        services = fake_services.services
        for protocol, impl in {
            Inventory: services.inventory,
            Photos: services.photos,
            Health: services.health,
            Care: services.care,
            Notes: services.notes,
            Household: services.household,
        }.items():
            if not container.has(protocol):
                container.provide(protocol, impl)
        admin = await fake_services.admin()
        async with container.db.transaction() as session:
            session.add(
                UserRow(id=1, telegram_user_id=1, display_name="A", role=Role.admin, joined_at=NOW)
            )
        room = (
            await services.inventory.quick_room(
                admin,
                "Den",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
            )
        ).id
        plant = (
            await services.inventory.create_plant(admin, NewPlant(room_id=room, nickname="Fern"))
        ).id
        async with container.db.transaction() as session:
            session.add(PlantRow(id=int(plant), nickname="Fern", added_by=1, added_at=NOW))
        monkeypatch.setattr("plantnurse.ai.dossier.fit", lambda inputs: "Watered on 2026-12-03.")
        logged: list[str] = []  # build_app resets the root logger, so caplog would see nothing
        monkeypatch.setattr(
            "plantnurse.ai.wiring.intelligence.logger.error", lambda msg, **kw: logged.append(msg)
        )
        async with container.db.transaction() as session:
            await emit(session, NoteAddedEvent(occurred_at=NOW, note_id=NoteId(1), plant_id=plant))
        await container.events.drain()
        assert logged == ["dossier rebuild refused by the date guard"]
        async with container.db.session() as session:
            assert (await session.execute(select(DossierRow.plant_id))).scalars().all() == []
    finally:
        await container.db.close()
