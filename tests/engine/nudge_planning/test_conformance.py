"""The nudge-store and entry-point suites (tests/contracts/nudges.py) against the real implementations,
on real services with the canonical household."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.enums import TaskKind, TaskOrigin
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId
from plantnurse.domain.nudges import AdminNotices, NudgeStore, UrgentAlerts
from plantnurse.domain.services import MessageMap, NewOccurrence, Users
from tests.contracts.nudges import (
    AdminNoticesConformance,
    NudgeStoreConformance,
    UrgentAlertsConformance,
)
from tests.contracts.subject import Subject
from tests.engine.nudge_planning.conftest import NudgeWorld


class RealNudgeArrange:
    """NudgeArrange over the real services: the canonical IDs, switches, occurrences, outbox."""

    def __init__(self, world: NudgeWorld) -> None:
        self.nw = world
        self.ids: Mapping[str, int] = world.ids
        self.store: NudgeStore = world.store
        self._n = 0

    def member_id(self, key: str) -> MemberId:
        return MemberId(self.ids[key])

    def plant_id(self, key: str) -> PlantId:
        return PlantId(self.ids[key])

    async def actor(self, key: str) -> Actor:
        member = await self.nw.w.container.get(Users).member(self.member_id(key))
        return member_actor(member.id, member.role)

    async def set_switches(
        self, member_key: str, *, care_messages: bool, urgent_alerts: bool
    ) -> None:
        await self.nw.switches(self.member_id(member_key), care=care_messages, urgent=urgent_alerts)

    async def occurrence(self, plant_key: str, kind: TaskKind = TaskKind.water) -> OccurrenceId:
        self._n += 1
        today = self.nw.w.today
        occ = await self.nw.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=self.plant_id(plant_key),
                kind=kind,
                origin=TaskOrigin.decision,
                due_on=today,
                earliest_on=today - timedelta(days=1),
                latest_on=today + timedelta(days=1),
                idempotency_key=f"conformance:{self._n}",
            ),
        )
        return occ.id

    async def events(self, event_type: str) -> list[Any]:
        return await self.nw.w.events(event_type)

    async def mapped_plant(self, chat_id: int, message_id: int) -> PlantId | None:
        return await self.nw.w.container.get(MessageMap).lookup(chat_id, message_id)

    async def telegram_id(self, member_key: str) -> int:
        return (
            await self.nw.w.container.get(Users).member(self.member_id(member_key))
        ).telegram_user_id

    def script_timeout(self) -> None: ...

    def script_forbidden(self) -> None: ...

    def transport_sends(self) -> int:
        return len(self.nw.sink.handed)

    def ai_calls(self) -> int:
        return 0


class TestRealNudgeStore(NudgeStoreConformance):
    @pytest.fixture
    def subject(self, canonical_world: NudgeWorld) -> Subject[NudgeStore]:
        w = canonical_world
        return Subject(impl=w.store, clock=w.clock, arrange=RealNudgeArrange(w))


class TestRealUrgentAlerts(UrgentAlertsConformance):
    @pytest.fixture
    def subject(self, canonical_world: NudgeWorld) -> Subject[UrgentAlerts]:
        w = canonical_world
        return Subject(
            impl=w.w.container.get(UrgentAlerts), clock=w.clock, arrange=RealNudgeArrange(w)
        )


class TestRealAdminNotices(AdminNoticesConformance):
    @pytest.fixture
    def subject(self, canonical_world: NudgeWorld) -> Subject[AdminNotices]:
        w = canonical_world
        return Subject(
            impl=w.w.container.get(AdminNotices), clock=w.clock, arrange=RealNudgeArrange(w)
        )
