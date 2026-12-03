"""The T21 wiring module: what register(container) provides and subscribes, and the startup synonym load."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.identify import Identifier
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.db.models.ai import SpeciesProfileRow, SpeciesSynonymRow
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.events import SpeciesSetEvent
from plantnurse.domain.ids import PlantId, SpeciesKey
from plantnurse.events import emit
from tests.fakes.claude_client import FakeClaudeClient, ok
from tests.fakes.factories_edges import species_output


async def test_register_provides_the_species_services_and_the_pregenerate_subscriber(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    fake = FakeClaudeClient()
    app = build_app(migrated_db, manual_clock, None, fake, packages=["plantnurse.ai"])
    container = app.container
    try:
        assert isinstance(container.get(SpeciesKnowledge), SqlSpeciesKnowledge)
        assert isinstance(container.get(Analyses), Analyses)
        assert isinstance(container.get(Identifier), Identifier)
        assert "ai.pregenerate_profile" in container.events.subscribers()
        for hook in container.startup_hooks:  # the synonym load is one of them
            await hook()
        async with container.db.session() as session:
            synonyms = (await session.execute(select(SpeciesSynonymRow.synonym))).scalars().all()
        assert "sansevieria trifasciata" in synonyms

        fake.script("species_profile", ok(species_output()), repeat=True)
        async with (
            container.db.transaction() as session
        ):  # a species was set: profile ahead of need
            await emit(
                session,
                SpeciesSetEvent(
                    occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
                    plant_id=PlantId(1),
                    species_key=SpeciesKey("hoya carnosa"),
                    previous_key=None,
                    confirmed=True,
                ),
            )
            await emit(
                session,
                SpeciesSetEvent(
                    occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
                    plant_id=PlantId(2),
                    species_key=None,  # cleared: nothing to generate
                    previous_key=SpeciesKey("hoya carnosa"),
                    confirmed=False,
                ),
            )
        await container.events.drain()
        assert fake.calls("species_profile") == 1
        async with container.db.session() as session:
            keys = (await session.execute(select(SpeciesProfileRow.species_key))).scalars().all()
        assert list(keys) == ["hoya"]
    finally:
        await container.db.close()
