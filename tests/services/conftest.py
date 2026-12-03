"""A real services wiring on a migrated temporary SQLite file, loaded with the canonical household.

T14's half (Care, Health, Notes, Tasks) does not exist yet in T10, so the bundle carries two
stand-ins: `StatusHealth`, which implements only Health.set_status (what `load_household` needs, through
the shared `set_plant_status` helper), and `NotBuilt` for everything else.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import select

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.actor import STRANGER, Actor, member_actor
from plantnurse.domain.enums import PlantStatus, Role, StatusSource
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Plant, ServicesBundle
from plantnurse.events import Event, event_class
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.plants import set_plant_status
from plantnurse.services.common.uow import UnitOfWork
from plantnurse.services.household.service import HouseholdService
from plantnurse.services.inventory.service import InventoryService
from plantnurse.services.message_map.service import MessageMapService
from plantnurse.services.people.service import UsersService
from plantnurse.services.photos.service import PhotosService
from tests.fakes.household import load_household

START = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)  # 06:00 in Berlin, the clock every suite expects
ZONE = "Europe/Berlin"


def make_settings(data_dir: Path) -> Settings:
    return Settings(
        _env_file=None,
        env="test",
        telegram_bot_token="123456:dummy",
        telegram_bot_username="test_plant_bot",
        admin_user_id=100001,
        anthropic_api_key="test-anthropic-key",
        data_dir=data_dir,
        default_time_zone=ZONE,
    )


class NotBuilt:
    """Stands in for T14's protocols: any use is a test bug in this task."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"{name}: Care, Health, Notes and Tasks are T14's")


class StatusHealth(NotBuilt):
    """Health.set_status only, as T14 will do it: through the shared set_plant_status helper."""

    def __init__(self, uow: UnitOfWork, inventory: InventoryService) -> None:
        self._uow = uow
        self._inventory = inventory

    async def set_status(
        self,
        actor: Actor,
        plant_id: PlantId,
        status: PlantStatus,
        *,
        reason: str,
        source: StatusSource,
    ) -> Plant:
        async with self._uow.transaction() as tx:
            tx.no_event()  # the status_changed event is T14's
            await set_plant_status(tx, plant_id, status)
        return await self._inventory.plant(plant_id)


@dataclass
class World:
    settings: Settings
    clock: ManualClock
    db: Database
    uow: UnitOfWork
    hooks: LifecycleHooks
    users: UsersService
    household: HouseholdService
    inventory: InventoryService
    photos: PhotosService
    message_map: MessageMapService
    bundle: ServicesBundle
    ids: Mapping[str, int] = field(default_factory=dict)
    admin: Actor = STRANGER  # set once the household is loaded
    helper: Actor = STRANGER

    async def events(self, event_type: str) -> list[Any]:
        stmt = select(OutboxRow).where(OutboxRow.event_type == event_type).order_by(OutboxRow.id)
        async with self.uow.session() as session:
            rows = (await session.execute(stmt)).scalars().all()
        cls: type[Event] = event_class(event_type)
        return [
            cls.model_validate(
                {**json.loads(r.payload), "event_id": r.id, "occurred_at": r.emitted_at}
            )
            for r in rows
        ]

    async def outbox_count(self) -> int:
        async with self.uow.session() as session:
            return len((await session.execute(select(OutboxRow.id))).scalars().all())


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One migrated database file, copied for every test (migrating takes a while)."""
    data = tmp_path_factory.mktemp("template") / "data"
    settings = make_settings(data)
    upgrade_to_head(settings, ManualClock(START))
    return settings.db_path


@pytest.fixture
def manual_clock() -> ManualClock:
    return ManualClock(START)


@pytest.fixture
async def bare_world(
    tmp_path: Path, template_db: Path, manual_clock: ManualClock
) -> AsyncIterator[World]:
    """A wired world with nothing in it."""
    data = tmp_path / "data"
    data.mkdir()
    settings = make_settings(data)
    shutil.copy(template_db, settings.db_path)
    db = Database(settings)
    uow = UnitOfWork(db, manual_clock)
    hooks = LifecycleHooks()
    users = UsersService(uow, hooks)
    household = HouseholdService(uow, settings.default_time_zone)
    inventory = InventoryService(uow, hooks, settings.photos_dir)
    photos = PhotosService(uow, settings.photos_dir)
    message_map = MessageMapService(uow)
    bundle = ServicesBundle(
        users=users,
        household=household,
        inventory=inventory,
        care=cast(Any, NotBuilt()),
        health=cast(Any, StatusHealth(uow, inventory)),
        notes=cast(Any, NotBuilt()),
        tasks=cast(Any, NotBuilt()),
        photos=photos,
        message_map=message_map,
    )
    yield World(
        settings=settings,
        clock=manual_clock,
        db=db,
        uow=uow,
        hooks=hooks,
        users=users,
        household=household,
        inventory=inventory,
        photos=photos,
        message_map=message_map,
        bundle=bundle,
    )
    await db.close()


@pytest.fixture
async def world(bare_world: World) -> World:
    """The canonical household (two members, three rooms, twelve plants) loaded as the admin."""
    admin = await bare_world.users.ensure_admin(100001)
    admin_actor = member_actor(admin.id, Role.admin)
    ids = await load_household(bare_world.bundle, admin_actor)
    bare_world.ids = ids
    bare_world.admin = admin_actor
    bare_world.helper = member_actor(cast(Any, ids["anna"]), Role.helper)
    return bare_world
