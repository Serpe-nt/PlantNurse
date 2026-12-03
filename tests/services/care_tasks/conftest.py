"""A real services wiring on a migrated temporary SQLite file through `services.register`.

Care, Health, Notes and Tasks are the real ones from `services.care_tasks`; the engine is
`RulesGuard`, provided on the container after registration (services look the guard up per call).
The canonical household is loaded as the admin.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

import pytest
from aiogram import Bot, Dispatcher
from fastapi import FastAPI
from sqlalchemy import select

from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container, Database, Heartbeats, JobRegistry
from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.actor import STRANGER, Actor, member_actor
from plantnurse.domain.engine import CareGuard, Engine
from plantnurse.domain.enums import Role
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    MessageMap,
    Notes,
    Photos,
    ServicesBundle,
    Tasks,
    Users,
)
from plantnurse.events import Event, EventBus, event_class
from plantnurse.services import register
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.uow import UnitOfWork
from tests.fakes.household import load_household
from tests.services.care_tasks.guard import RulesGuard
from tests.services.conftest import make_settings


def build_container(settings: Settings, clock: ManualClock, db: Database) -> Container:
    container = Container(
        settings=settings,
        clock=clock,
        db=db,
        events=EventBus(db, clock),
        jobs=JobRegistry(),
        heartbeats=Heartbeats(clock, offline=True),
        bot=Bot(token=settings.telegram_bot_token.get_secret_value()),
        dispatcher=Dispatcher(),
        web=FastAPI(),
        ai_client=None,
    )
    with container.registering():
        register(container)
    return container


def bundle_of(container: Container) -> ServicesBundle:
    return ServicesBundle(
        users=container.get(Users),
        household=container.get(Household),
        inventory=container.get(Inventory),
        care=container.get(Care),
        health=container.get(Health),
        notes=container.get(Notes),
        tasks=container.get(Tasks),
        photos=container.get(Photos),
        message_map=container.get(MessageMap),
    )


@dataclass
class CareWorld:
    settings: Settings
    clock: ManualClock
    db: Database
    uow: UnitOfWork
    container: Container
    bundle: ServicesBundle
    guard: RulesGuard
    hooks: LifecycleHooks
    ids: Mapping[str, int] = field(default_factory=dict)
    admin: Actor = STRANGER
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


@pytest.fixture
async def care_world(
    tmp_path: Path, template_db: Path, manual_clock: ManualClock
) -> AsyncIterator[CareWorld]:
    data = tmp_path / "data"
    data.mkdir()
    settings = make_settings(data)
    shutil.copy(template_db, settings.db_path)
    db = Database(settings)
    container = build_container(settings, manual_clock, db)
    bundle = bundle_of(container)
    guard = RulesGuard(bundle, manual_clock)
    container.provide(CareGuard, cast(Any, guard))
    container.provide(Engine, cast(Any, guard))
    for hook in container.startup_hooks:
        await hook()
    admin = member_actor((await bundle.users.admin()).id, Role.admin)
    ids = await load_household(bundle, admin)
    guard.know(ids)
    world = CareWorld(
        settings=settings,
        clock=manual_clock,
        db=db,
        uow=UnitOfWork(db, manual_clock),
        container=container,
        bundle=bundle,
        guard=guard,
        hooks=container.get(LifecycleHooks),
        ids=ids,
        admin=admin,
        helper=member_actor(cast(Any, ids["anna"]), Role.helper),
    )
    yield world
    await db.close()
