"""Fixtures of the nudges tests: the harness with the nudges (and plants) sub-packages and a release runner.

The engine's release job (nudges.md section 5) is not the bot's, so the Runner here plays it just far enough
to drive the real sink: eligibility, begin_attempt, deliver, record_outcome. The fakes' events are not
bridged to the container's bus, so the Runner also hands each new event to the bot's subscribers.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import timedelta
from typing import Any

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.enums import (
    NUDGE_SWITCH,
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    PlantStatus,
    Role,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import DeliveryId, MemberId, NudgeId, OccurrenceId, PlantId, RoomId
from plantnurse.domain.nudges import (
    CareItem,
    CareMessageContent,
    DeliveryFailed,
    DeliverySent,
    DeliveryUncertain,
    EveningReminderContent,
    NewNudge,
    Nudge,
    NudgeContent,
    NudgeSink,
    RoomGroup,
    SoilWalkLink,
)
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.fakes.nudges import FakeNudgeArrange

__all__ = ["ADMIN", "HELPER", "BotArrange", "Harness", "Runner", "nudge_harness", "runner"]


PUMP_ROUNDS = 400  # 2 s of real time: a hung handler fails the test instead of hanging it


class Runner:
    """Plays the engine around the sink: creates nudges, releases them, delivers, and relays events."""

    def __init__(self, h: Harness) -> None:
        self.h = h
        self.cursor = 0
        self.crash_after: int | None = None
        self.delivered = 0

    @property
    def world(self) -> Any:
        return self.h.world

    @property
    def sink(self) -> NudgeSink:
        return self.h.app.container.get(NudgeSink)

    def member(self, key: str) -> MemberId:
        return MemberId(self.h.ids[key])

    def actor(self, key: str, role: Role = Role.helper) -> Actor:
        return member_actor(self.member(key), role)

    def plant(self, key: str) -> PlantId:
        return PlantId(self.h.ids[key])

    async def item(
        self,
        plant_key: str,
        kind: TaskKind = TaskKind.water,
        *,
        room: str | None = None,
        origin: TaskOrigin = TaskOrigin.decision,
        days_late: int = 0,
        must_do: bool = False,
    ) -> CareItem:
        """An open occurrence through the Tasks fake, as a care-message item."""
        occ = await self.h.make_due(plant_key, kind, days_late=days_late)
        plant = await self.world.services.inventory.plant(self.plant(plant_key))
        room_id = plant.placement.room_id if plant.placement is not None else None
        return CareItem(
            occurrence_id=occ.id,
            plant_id=plant.id,
            room_id=room_id,
            kind=kind,
            origin=origin,
            must_do=must_do,
            alert=False,
            care_state_revision=plant.care_state_revision,
        )

    @staticmethod
    def rooms(items: Sequence[CareItem]) -> tuple[RoomGroup, ...]:
        groups: dict[Any, list[CareItem]] = {}
        for it in items:
            groups.setdefault(it.room_id, []).append(it)
        return tuple(RoomGroup(room_id=r, items=tuple(v)) for r, v in groups.items())

    async def care_content(self, items: Sequence[CareItem], **extra: Any) -> CareMessageContent:
        trouble: list[CareItem] = []
        rest: list[CareItem] = []
        for it in items:
            plant = await self.world.services.inventory.plant(it.plant_id)
            bad = plant.status is not PlantStatus.healthy
            (
                trouble
                if bad and it.kind in (TaskKind.water, TaskKind.check, TaskKind.refill)
                else rest
            ).append(it)
        photos = tuple(i for i in rest if i.kind is TaskKind.photo_request)
        rest = [i for i in rest if i.kind is not TaskKind.photo_request]
        return CareMessageContent(
            local_date=self.h.world.services.store.today(),
            weather=None,
            trouble=self.rooms(trouble),
            rooms=self.rooms(rest),
            photo_requests=photos,
            **extra,
        )

    async def create(
        self,
        content: NudgeContent,
        members: Sequence[str],
        *,
        key: str | None = None,
        plant_id: PlantId | None = None,
    ) -> Nudge:
        store = self.world.nudges
        nudge: Nudge = await store.create(
            NewNudge(
                kind=content.kind,
                local_date=self.h.world.services.store.today(),
                idempotency_key=key or f"{content.kind.value}:{len(store.nudges) + 1}",
                plant_id=plant_id,
                content=content,
                release_at=self.h.clock.now(),
                recipients=tuple(self.member(m) for m in members),
            )
        )
        return nudge

    async def release(self) -> None:
        """One tick of the engine's release job (nudges.md section 5), then relay the events."""
        store, users, now = self.world.nudges, self.world.services.users, self.h.clock.now()
        for n in await store.due_nudges(now):
            await store.release(n.id)
        for due in await store.due_deliveries(now):
            nudge, delivery = due.nudge, due.delivery
            switch = NUDGE_SWITCH[nudge.kind]
            if not await users.is_eligible(delivery.member_id, switch):
                member = await users.member(delivery.member_id)
                reason = (
                    DeliveryReason.not_member if member.removed_at else DeliveryReason.switch_off
                )
                await store.skip(delivery.id, reason)
                continue
            if self.crash_after is not None and self.delivered >= self.crash_after:
                return
            started = await store.begin_attempt(delivery.id)
            outcome = await self.sink.deliver(nudge, started)
            await store.record_outcome(delivery.id, outcome)
            self.delivered += 1
        await self.emit()

    async def emit(self) -> None:
        """Give every event the fakes recorded since the last call to the bot's subscribers."""
        events = self.h.app.container.events
        store = self.h.world.services.store
        while self.cursor < len(store.events):
            event = store.events[self.cursor]
            self.cursor += 1
            for sub in events._by_type.get(event.event_type, []):
                await self.pumped(sub.handler(event))
        await self.h.pump()

    async def pumped(self, work: Awaitable[Any]) -> Any:
        """Await work that waits on the render queue, draining the queue until it finishes."""
        task = asyncio.ensure_future(work)
        for _ in range(PUMP_ROUNDS):
            if task.done():
                return task.result()
            await asyncio.sleep(0.005)
            await self.h.drain.drain()
        task.cancel()
        raise AssertionError("the render queue did not settle")

    async def tap(self, uid: int, label: str, *, emit: bool = True) -> None:
        """Tap a button on the member's newest message and let the bot work.

        With emit the events it caused are relayed to the subscribers too; without, the tap lands before
        the event of an earlier change was seen (the race a stale button is about)."""
        self.h.tap(uid, label)
        self.h.clock.advance(timedelta(seconds=2))  # past the callback throttle
        await self.h.pump()
        if emit:
            await self.emit()

    def number_of(self, uid: int, name: str) -> int:
        """The number the member's newest page shows beside a plant's name."""
        found = re.search(rf"(\d+)\. \S+ <b>{re.escape(name)}</b>", self.text(uid))
        assert found, f"{name!r} is not on {self.text(uid)!r}"
        return int(found.group(1))

    async def open(self, uid: int, name: str) -> None:
        """Tap the item button of a plant on the member's newest page."""
        number = self.number_of(uid, name)
        button = next(b for b in self.h.buttons(uid) if b.text.split(" ")[0] == str(number))
        assert button.callback_data is not None
        await self.tap_data(uid, self.h.screen(uid).message_id, button.callback_data)

    async def tap_data(self, uid: int, message_id: int, data: str) -> None:
        self.h.session.callback(uid, message_id, data)
        self.h.clock.advance(timedelta(seconds=2))
        await self.h.pump()
        await self.emit()

    def text(self, uid: int) -> str:
        return self.h.screen(uid).text

    def labels(self, uid: int) -> list[str]:
        return [b.text for b in self.h.buttons(uid)]

    def care(self, kind: str | None = None) -> list[Any]:
        """Care entries the Care fake holds, optionally of one kind."""
        entries = list(self.world.services.store.care_entries.values())
        return [e for e in entries if kind is None or e.kind.value == kind]

    async def open_claim(self, item: CareItem, who: str = "anna") -> None:
        """A claim made through Tasks, as if the member had tapped "I'll water this"."""
        await self.world.services.tasks.claim(self.actor(who), item.occurrence_id)

    async def sheet(
        self,
        plant_key: str,
        kind: TaskKind = TaskKind.water,
        *,
        members: Sequence[str] = ("alex", "anna"),
        uid: int = HELPER,
        days_late: int = 0,
    ) -> CareItem:
        """A fresh one-item care message to the members; the member uid opens the item's sheet."""
        item = await self.item(plant_key, kind, days_late=days_late)
        await self.create(await self.care_content([item]), members)
        await self.release()
        await self.open(uid, (await self.world.services.inventory.plant(item.plant_id)).nickname)
        return item

    async def deliver(self, event: Any) -> None:
        """Through the real outbox and bus, as the owning service would have written the event."""
        container = self.h.app.container
        async with container.db.transaction() as session:
            await container.events.emit(session, event)
        await self.pumped(container.events.drain())
        await self.h.pump()

    async def settle(self) -> None:
        self.h.clock.advance(timedelta(seconds=2))
        await self.emit()

    async def state_of(self, nudge: Nudge, key: str) -> DeliveryState:
        state: DeliveryState = next(
            d.state
            for d in await self.world.nudges.deliveries(nudge.id)
            if d.member_id == self.member(key)
        )
        return state

    def walk(self, room: str, items: Sequence[CareItem]) -> SoilWalkLink:
        return SoilWalkLink(
            room_id=RoomId(self.h.ids[room]),
            occurrence_ids=tuple(i.occurrence_id for i in items),
            plant_ids=tuple(i.plant_id for i in items),
        )


class BotArrange(FakeNudgeArrange):
    """The NudgeArrange of the conformance suite, wired to the harness's real transport."""

    def __init__(self, h: Harness) -> None:
        super().__init__(h.world.services, h.world.nudges, h.world.sink, h.ids)
        self.h = h

    def script_timeout(self) -> None:
        self.h.session.script_timeout(SendMessage)

    def script_forbidden(self) -> None:
        self.h.session.script_error(
            SendMessage,
            TelegramForbiddenError(
                SendMessage(chat_id=0, text=""), "Forbidden: bot was blocked by the user"
            ),
        )

    def transport_sends(self) -> int:
        return sum(1 for c in self.h.session.calls if isinstance(c, SendMessage))

    def ai_calls(self) -> int:
        return sum(self.h.ai.world.api_calls.values()) if hasattr(self.h.ai, "world") else 0


@pytest.fixture
async def nudge_harness(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(
        subpackages=["plants", "nudges"], miniapp_url="https://app.example/"
    )
    return h


@pytest.fixture
async def runner(nudge_harness: Harness) -> Runner:
    return Runner(nudge_harness)


# re-exported so tests import everything from one place
_ = (
    DeliveryFailed,
    DeliverySent,
    DeliveryUncertain,
    EveningReminderContent,
    NudgeId,
    DeliveryId,
    OccurrenceId,
    NudgeKind,
)
