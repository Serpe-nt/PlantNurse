"""Fixtures of the art tests: the real ArtService on a migrated database with the services fake behind
it (art switch, inventory), a scripted provider and nothing from the network."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from plantnurse.art.service import ArtService
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.models.services import UserRow
from plantnurse.domain.actor import member_actor
from plantnurse.domain.enums import Role
from tests.art.arrange import ArtWorld, ScriptedProvider, drive
from tests.fakes.services import FakeServices


@pytest.fixture
async def world(manual_clock: ManualClock, migrated_db: Settings) -> AsyncIterator[ArtWorld]:
    db = Database(migrated_db)
    services = FakeServices(manual_clock, default_time_zone="Europe/Berlin")
    member = drive(services.users.ensure_admin(services.store.admin_telegram_id))
    async with db.transaction() as session:  # decided_by points at users.id
        session.add(
            UserRow(
                id=member.id,
                telegram_user_id=services.store.admin_telegram_id,
                display_name="Admin",
                role=Role.admin,
                joined_at=manual_clock.now(),
            )
        )
    provider = ScriptedProvider()
    holder: list[ArtWorld] = []
    service = ArtService(
        db=db,
        clock=manual_clock,
        data_dir=migrated_db.data_dir,
        art_dir=migrated_db.art_dir,
        provider=provider,
        household=lambda: services.household,
        inventory=lambda: services.inventory,
        has_key=lambda: holder[0].key_on,
    )
    art_world = ArtWorld(
        clock=manual_clock,
        settings=migrated_db,
        services=services,
        service=service,
        provider=provider,
        admin=member_actor(member.id, member.role),
    )
    holder.append(art_world)
    art_world.arrange.art_on(True)  # a fresh subject has art on, a key and the default cap
    try:
        yield art_world
    finally:
        await db.close()
