"""Acceptance 15: what register(container) provides and subscribes (T25), exercised through the real event
bus on a migrated database: a fact change rebuilds the dossier, a deleted photo discards its analyses, a purged
plant takes its dossier."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from plantnurse.ai.analyses import Analyses, AnalysisKey
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.late import Late
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.models.ai import AnalysisRow, DossierRow
from plantnurse.db.models.services import PlantRow, UserRow
from plantnurse.domain.ai import PlantIntelligence, SpeciesKnowledge
from plantnurse.domain.enums import (
    Compass8,
    Effort,
    ObstructionPreset,
    Role,
    Route,
    WindowSizePreset,
)
from plantnurse.domain.events import (
    NoteAddedEvent,
    PhotoDeletedEvent,
    PlantPurgedEvent,
    SpeciesSetEvent,
)
from plantnurse.domain.ids import AttachmentId, NoteId, PlantId, SpeciesKey
from plantnurse.domain.services import Care, Health, Household, Inventory, NewPlant, Notes, Photos
from plantnurse.events import emit
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.factories_edges import diagnose_output
from tests.fakes.plugin_core import FakeWorld

NOW = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


async def test_register_provides_the_intelligence_services_and_the_subscribers(
    migrated_db: Settings, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    container = app.container
    try:
        assert container.has(PlantIntelligence)
        assert isinstance(container.get(Dossiers), Dossiers)
        assert isinstance(container.get(Late), Late)
        assert isinstance(container.get(Analyses), Analyses)
        assert container.has(SpeciesKnowledge)
        names = set(container.events.subscribers())
        assert {
            "ai.dossier.plant_created",
            "ai.dossier.species_set",
            "ai.dossier.placement_changed",
            "ai.dossier.status_changed",
            "ai.dossier.diagnosis_recorded",
            "ai.dossier.plan_recorded",
            "ai.dossier.note_added",
            "ai.dossier.care_logged",
            "ai.dossier.species_profile_changed",
            "ai.discard_photo",
            "ai.purge_plant",
        } <= names

        services = fake_services.services
        provided: dict[Any, Any] = {
            Inventory: services.inventory,
            Photos: services.photos,
            Health: services.health,
            Care: services.care,
            Notes: services.notes,
            Household: services.household,
        }
        for protocol, impl in provided.items():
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
            await session.flush()
        # a fact changes: the subscriber rebuilds the dossier through the bus
        async with container.db.transaction() as session:
            await emit(session, NoteAddedEvent(occurred_at=NOW, note_id=NoteId(1), plant_id=plant))
        await container.events.drain()
        async with container.db.session() as session:
            assert (await session.execute(select(DossierRow.plant_id))).scalars().all() == [
                int(plant)
            ]
        # a note for a plant nobody knows: nothing to build, nothing raised
        async with container.db.transaction() as session:
            await emit(
                session,
                SpeciesSetEvent(
                    occurred_at=NOW,
                    plant_id=PlantId(999),
                    species_key=SpeciesKey("x"),
                    previous_key=None,
                    confirmed=False,
                ),
            )
        await container.events.drain()
        # a deleted photo discards its analyses; a purged plant takes its dossier
        analyses = container.get(Analyses)
        key = AnalysisKey(
            route=Route.diagnose,
            model="claude-sonnet-5-5",
            effort=Effort.medium,
            prompt_shared="shared_v1",
            prompt_route="diagnose_v1",
            schema_hash="0" * 64,
            image_hashes=("h1",),
        )
        await analyses.put(
            key,
            diagnose_output().model_dump(mode="json"),
            "claude-sonnet-5-5",
            plant_id=plant,
            plant_revision=1,
            applied=True,
        )
        async with container.db.transaction() as session:
            await emit(
                session,
                PhotoDeletedEvent(
                    occurred_at=NOW,
                    attachment_id=AttachmentId(1),
                    plant_id=plant,
                    blob_hashes=("h1",),
                    blob_deleted=True,
                ),
            )
        await container.events.drain()
        async with container.db.session() as session:
            assert (await session.execute(select(AnalysisRow.id))).scalars().all() == []
        async with container.db.transaction() as session:
            await emit(session, PlantPurgedEvent(occurred_at=NOW, plant_id=plant, blob_hashes=()))
        await container.events.drain()
        async with container.db.session() as session:
            assert (await session.execute(select(DossierRow.plant_id))).scalars().all() == []
    finally:
        await container.db.close()
