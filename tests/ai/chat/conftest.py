"""Fixtures of the T31 tests: the real chat, router, summariser and conversation store on a migrated SQLite
database, the shared fake Claude client behind the real gateway (or the real SDK over a mock transport for wire
tests), and the services, engine, light and weather fakes.

The services fakes keep their plants and members in memory while `conversations`, `dossiers` and `ai_calls`
have foreign keys to the real `plants` and `users` tables, so the rig writes mirror rows with the same IDs.
"""

from __future__ import annotations

import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select

from plantnurse.ai.chat import SqlChat
from plantnurse.ai.conversations import Conversations
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.fake_client import WireLog, wire_client
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_check import GuardChecker
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.ai.router import SqlRouter
from plantnurse.ai.sessions import ChatGateway
from plantnurse.ai.summarise import Summariser
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.db.models.ai import ChatMessageRow
from plantnurse.db.models.services import PlantRow, UserRow
from plantnurse.domain.actor import STRANGER, SYSTEM, Actor, member_actor
from plantnurse.domain.ai import (
    ChatEvent,
    ChatTurnRequest,
    GuardCheckOutput,
    LedgerQueries,
    RouterOutput,
    SpeciesKnowledge,
    TurnFinal,
)
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CheckKind,
    Compass8,
    ObstructionPreset,
    PhotoSource,
    PlantStatus,
    ReadingLevel,
    Role,
    Route,
    StatusSource,
    WindowSizePreset,
)
from plantnurse.domain.ids import AttachmentId, MemberId, PlantId, RoomId, SpeciesKey
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    NewPlant,
    Notes,
    Photos,
    ReadingInput,
    Users,
)
from tests.fakes.claude_client import Answer, FakeClaudeClient, ok, route_of
from tests.fakes.factories_edges import summarise_output
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import FakeWorld

NOW = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
ADMIN = member_actor(MemberId(1), Role.admin)
HELPER = member_actor(MemberId(2), Role.helper)
HELPER2 = member_actor(MemberId(3), Role.helper)
IDLE = timedelta(minutes=31)


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (2400, 1800)) -> bytes:
    """A solid picture larger than 1568 px, so the stored copy differs from the original."""
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="JPEG", quality=90)
    return out.getvalue()


class Rig:
    def __init__(
        self,
        db: Database,
        clock: ManualClock,
        world: FakeWorld,
        fake: FakeClaudeClient,
        gateway: Gateway,
        ledger: Ledger,
    ) -> None:
        self.db, self.clock, self.world, self.fake = db, clock, world, fake
        self.services = world.services
        self.weather = FakeWeather(clock)
        self.light = FakeLight(clock, self.weather)
        provided: dict[type[Any], object] = {
            Inventory: self.services.inventory,
            Photos: self.services.photos,
            Health: self.services.health,
            Care: self.services.care,
            Notes: self.services.notes,
            Household: self.services.household,
            Users: self.services.users,
            Engine: world.engine,
            SpeciesKnowledge: world.profiles,
            CareAdvisor: world.advisor,
            Light: self.light,
            Weather: self.weather,
            Ledger: ledger,
        }
        self.provided = provided
        self.ports = Ports(lambda t: provided[t], lambda t: t in provided)
        self.gateway = ChatGateway(gateway)
        self.conversations = Conversations(db, clock)
        self.dossiers = Dossiers(db=db, clock=clock, ports=self.ports)
        self.summariser = Summariser(
            conversations=self.conversations, gateway=self.gateway, ports=self.ports, clock=clock
        )
        self.chat = SqlChat(
            conversations=self.conversations,
            summariser=self.summariser,
            guard_checker=GuardChecker(self.gateway),
            gateway=self.gateway,
            ports=self.ports,
            dossiers=lambda: self.dossiers,
            users=lambda: self.services.users,
            clock=clock,
        )
        self.router = SqlRouter(
            gateway=self.gateway,
            ports=self.ports,
            ledger=lambda: ledger,
            users=lambda: self.services.users,
            clock=clock,
        )
        self.admin: Actor = None  # type: ignore[assignment]
        self._rooms: dict[str, RoomId] = {}
        self._photos = 0

    async def start(self) -> Rig:
        self.admin = await self.world.admin()
        assert self.admin.member_id == ADMIN.member_id
        users = self.services.users
        for n in (2, 3):  # the helpers of tests.fakes.ai_routes: member IDs 2 and 3
            invite = await users.create_invite(self.admin)
            member = await users.redeem_invite(invite.code, 7000 + n, f"Member {n}")
            assert member.id == n
        async with self.db.transaction() as session:
            for member_id, role in ((1, Role.admin), (2, Role.helper), (3, Role.helper)):
                session.add(
                    UserRow(
                        id=member_id,
                        telegram_user_id=7000 + member_id,
                        display_name=f"Member {member_id}",
                        role=role,
                        joined_at=NOW,
                    )
                )
        return self

    def actor(self, name: str) -> Actor:
        return {
            "admin": ADMIN,
            "helper": HELPER,
            "helper2": HELPER2,
            "system": SYSTEM,
            "stranger": STRANGER,
        }[name]

    async def room(self, name: str = "Living room") -> RoomId:
        if name not in self._rooms:
            self._rooms[name] = (
                await self.services.inventory.quick_room(
                    self.admin,
                    name,
                    Compass8.s,
                    window=WindowSizePreset.medium,
                    obstruction=ObstructionPreset.open_sky,
                )
            ).id
        return self._rooms[name]

    async def plant(
        self,
        nickname: str = "Fern",
        *,
        species_key: str | None = None,
        room: str | None = None,
        status: PlantStatus = PlantStatus.healthy,
        **facts: Any,
    ) -> PlantId:
        plant = await self.services.inventory.create_plant(
            self.admin,
            NewPlant(
                room_id=await self.room(room or "Living room"),
                nickname=nickname,
                species_key=None if species_key is None else SpeciesKey(species_key),
                **facts,
            ),
        )
        async with self.db.transaction() as session:
            session.add(PlantRow(id=int(plant.id), nickname=nickname, added_by=1, added_at=NOW))
        if status is not PlantStatus.healthy:
            await self.services.health.set_status(
                self.admin, plant.id, status, reason="arranged", source=StatusSource.admin
            )
        return plant.id

    async def photo(
        self, plant_id: PlantId, color: tuple[int, int, int] = (20, 120, 40)
    ) -> AttachmentId:
        self._photos += 1
        attachment = await self.services.photos.add(
            self.admin,
            plant_id,
            jpeg(color),
            source=PhotoSource.diagnosis,
            operation_id=f"op-{self._photos}",
        )
        return attachment.id

    async def reading(self, plant_id: PlantId, level: ReadingLevel = ReadingLevel.wet) -> None:
        await self.services.care.record_reading(
            self.admin, plant_id, ReadingInput(check_kind=CheckKind.finger_depth, level=level)
        )

    async def hold(self, plant_id: PlantId, kind: str) -> None:
        """A water hold from a wet reading; a feed hold from a plant in trouble."""
        if kind == "water":
            await self.reading(plant_id, ReadingLevel.wet)
        else:
            await self.services.health.set_status(
                self.admin,
                plant_id,
                PlantStatus.stressed,
                reason="arranged",
                source=StatusSource.admin,
            )

    async def say(
        self,
        who: Actor,
        plant: PlantId | None,
        text: str = "How is it doing?",
        attachment: AttachmentId | None = None,
    ) -> list[ChatEvent]:
        request = ChatTurnRequest(plant_id=plant, text=text, attachment_id=attachment)
        return [e async for e in self.chat.turn(request, who)]

    async def final(
        self, who: Actor, plant: PlantId | None, text: str = "How is it doing?", **kw: Any
    ) -> TurnFinal:
        last = (await self.say(who, plant, text, **kw))[-1]
        assert isinstance(last, TurnFinal), last
        return last

    async def messages(self) -> list[ChatMessageRow]:
        async with self.db.session() as session:
            rows = list(
                (
                    await session.execute(select(ChatMessageRow).order_by(ChatMessageRow.id))
                ).scalars()
            )
            session.expunge_all()
            return rows

    def requests(self, route: str = "chat") -> list[dict[str, Any]]:
        return [r.body for r in self.fake.requests if r.route == route]

    async def idle(self) -> None:
        """Past the idle time, then the job that closes idle sessions."""
        self.clock.advance(IDLE)
        await self.chat.close_idle_sessions()


@pytest.fixture
async def rig(
    db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    fake: FakeClaudeClient,
    gateway: Gateway,
    ledger: Ledger,
) -> Rig:
    return await Rig(db, manual_clock, fake_services, fake, gateway, ledger).start()


class ChatArrange:
    """The hooks the Chat and Router suites use, over the rig."""

    def __init__(self, rig: Rig, queries: SqlLedgerQueries) -> None:
        self._rig = rig
        self._queries = queries
        self._summaries = False

    def actor(self, name: str) -> Actor:
        return self._rig.actor(name)

    async def plant(
        self, nickname: str, species_key: str | None = None, room: str | None = None
    ) -> PlantId:
        return await self._rig.plant(nickname, species_key=species_key, room=room)

    async def hold(self, plant_id: PlantId, kind: str) -> None:
        await self._rig.hold(plant_id, kind)

    def script(
        self,
        route: Route | str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self._rig.fake.script(str(route), answer, repeat=repeat, match=match)

    def unavailable(self, on: bool = True) -> None:
        self._rig.fake.set_available(not on)

    def api_calls(self, route: Route | str) -> int:
        return self._rig.fake.calls(str(route))

    async def end_session(self, member_id: MemberId, plant_id: PlantId | None) -> None:
        await self._rig.idle()

    def ledger(self) -> LedgerQueries:
        return self._queries


def default_summary() -> Answer:
    return ok(summarise_output())


# -- wire helpers -------------------------------------------------------------------------------
def markers(node: Any) -> int:
    """How many cache_control entries a request body holds."""
    if isinstance(node, dict):
        return int("cache_control" in node) + sum(markers(v) for v in node.values())
    if isinstance(node, list):
        return sum(markers(v) for v in node)
    return 0


def stripped(node: Any) -> Any:
    """The body without cache markers (and without the per-request diagnostics)."""
    if isinstance(node, dict):
        return {
            k: stripped(v) for k, v in node.items() if k not in ("cache_control", "diagnostics")
        }
    if isinstance(node, list):
        return [stripped(v) for v in node]
    return node


def wire_text(body: dict[str, Any]) -> str:
    return json.dumps(stripped(body), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def is_prefix(earlier: dict[str, Any], later: dict[str, Any]) -> bool:
    """Request N with cache markers stripped is a strict prefix of request N+1 on the serialised wire body:
    everything but the closing brackets of the message list is the same bytes, and the later one goes on."""
    a, b = stripped(earlier), stripped(later)
    if {k: v for k, v in a.items() if k != "messages"} != {
        k: v for k, v in b.items() if k != "messages"
    }:
        return False

    def ser(m: Any) -> str:
        return json.dumps(m, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    head = ser(a["messages"])[:-1]
    return ser(b["messages"]).startswith(head) and len(b["messages"]) > len(a["messages"])


def reply_for(body: dict[str, Any]) -> str:
    route = route_of(body)
    if route == "guard_check":
        return GuardCheckOutput(
            contradicts_water_hold=False, contradicts_feed_hold=False
        ).model_dump_json()
    if route == "router":
        return RouterOutput(choice="plant", plant_number=1).model_dump_json()
    if route == "summarise":
        return summarise_output(summary="A short summary.").model_dump_json()
    return "A short answer about the plant."


@pytest.fixture
async def wired(
    db: Database, manual_clock: ManualClock, fake_services: FakeWorld, ledger: Ledger
) -> tuple[Rig, WireLog]:
    """The rig behind the real SDK over a mock transport: what is sent is what the tests read."""
    client, log = wire_client(reply_for)
    gateway = Gateway(client, ledger, manual_clock)
    rig = await Rig(db, manual_clock, fake_services, FakeClaudeClient(), gateway, ledger).start()
    return rig, log
