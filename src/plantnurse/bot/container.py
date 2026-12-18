"""The bot's view of the container: BotDeps, screen contexts and the shared runtime state.

BotRuntime holds the process-memory state of the update pipeline (throttle times, text queues, the
stranger refusals, in-flight counters) and the objects the helpers need. It is provided on the container
under its own class, so sub-packages never build their own.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

from plantnurse.bot.registry import BotRegistryImpl
from plantnurse.bot.storage import SqliteStorage
from plantnurse.bot.ui.albums import AlbumCollector
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.clock import Clock
from plantnurse.config import Settings
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    Chat,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    SpeciesKnowledge,
    Translations,
)
from plantnurse.domain.ai import Router as PlantRouter
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import BotDeps, ScreenContext
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import DecisionStore, Engine
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import NotFound
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.render import Render
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    MessageMap,
    Notes,
    Photos,
    Tasks,
    Users,
)

logger = logging.getLogger(__name__)


def get_deps(container: Container) -> BotDeps:
    """Every protocol of the contracts from the container; a missing one names itself in the error."""
    g = container.get
    return BotDeps(
        users=g(Users),
        household=g(Household),
        inventory=g(Inventory),
        care=g(Care),
        health=g(Health),
        notes=g(Notes),
        tasks=g(Tasks),
        photos=g(Photos),
        message_map=g(MessageMap),
        engine=g(Engine),
        decisions=g(DecisionStore),
        nudge_store=g(NudgeStore),
        care_advisor=g(CareAdvisor),
        light=g(Light),
        weather=g(Weather),
        intelligence=g(PlantIntelligence),
        species=g(SpeciesKnowledge),
        photo_comparison=g(PhotoComparison),
        chat=g(Chat),
        plant_router=g(PlantRouter),
        ledger=g(LedgerQueries),
        translations=g(Translations),
        render=g(Render),
        art=g(ArtLibrary),
        events=container.events,
        state=container.state_for("bot"),
        clock=container.clock,
        settings=container.settings,
    )


async def member_language(deps: BotDeps, actor: Actor) -> Language:
    """The language of the member the actor is; English for the system actor and a stranger."""
    if actor.member_id is None:
        return Language.en
    try:
        return (await deps.users.member(actor.member_id)).language
    except NotFound:  # a member removed a moment ago
        return Language.en


async def screen_context(deps: BotDeps, actor: Actor, chat_id: int) -> ScreenContext:
    """The context a screen is drawn in; `lang` is the language of the member it is drawn for."""
    now = deps.clock.now()
    zone = ZoneInfo(await deps.household.time_zone())
    return ScreenContext(
        actor=actor,
        chat_id=chat_id,
        deps=deps,
        now=now,
        today=now.astimezone(zone).date(),
        lang=await member_language(deps, actor),
    )


class Turn:
    """One text's place in its member's queue: texts run one at a time, in arrival order."""

    def __init__(self, prev: asyncio.Future[None] | None, mine: asyncio.Future[None]) -> None:
        self._prev, self._mine = prev, mine
        self._waited = False

    async def wait(self) -> None:
        if not self._waited:
            self._waited = True
            if self._prev is not None:
                await asyncio.shield(self._prev)

    def release(self) -> None:
        if not self._mine.done():
            self._mine.set_result(None)

    async def finish(self) -> None:
        """For an update that ended before its turn came: wait for the earlier ones, then pass on."""
        await self.wait()
        self.release()

    async def __aenter__(self) -> Turn:
        await self.wait()
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.release()


class BotRuntime:
    def __init__(
        self,
        container: Container,
        registry: BotRegistryImpl,
        storage: SqliteStorage,
        out: TelegramOut,
        albums: AlbumCollector,
    ) -> None:
        self.container = container
        self.registry = registry
        self.storage = storage
        self.out = out
        self.albums = albums
        self.clock: Clock = container.clock
        self.settings: Settings = container.settings
        self.inflight = 0
        self.last_callback: dict[
            int, datetime
        ] = {}  # user ID -> instant of the last acting callback
        self.last_turn: dict[int, asyncio.Future[None]] = {}
        self.refused: dict[int, date] = {}  # stranger user ID -> household day of the last refusal
        self.group_handled: set[int] = set()
        self._nav_locks: dict[int, asyncio.Lock] = {}
        self._deps: BotDeps | None = None

    def deps(self) -> BotDeps:
        if self._deps is None:
            self._deps = get_deps(self.container)
        return self._deps

    async def context(self, actor: Actor, chat_id: int) -> ScreenContext:
        return await screen_context(self.deps(), actor, chat_id)

    async def language(self, actor: Actor) -> Language:
        return await member_language(self.deps(), actor)

    def navigator(self, actor: Actor, chat_id: int) -> Navigator:
        return Navigator(self, actor, chat_id)

    def take_turn(self, user_id: int) -> Turn:
        """Join the member's text queue. Must run before any await, so the order is arrival order."""
        mine: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        turn = Turn(self.last_turn.get(user_id), mine)
        self.last_turn[user_id] = mine
        return turn

    def nav_lock(self, chat_id: int) -> asyncio.Lock:
        lock = self._nav_locks.get(chat_id)
        if lock is None:
            lock = self._nav_locks[chat_id] = asyncio.Lock()
        return lock

    async def may_refuse(self, user_id: int) -> bool:
        """True once per household-local day for a stranger (and notes it); False for repeat refusals."""
        tz = ZoneInfo(await self.deps().household.time_zone())
        today = self.clock.now().astimezone(tz).date()
        if self.refused.get(user_id) == today:
            return False
        self.refused[user_id] = today
        return True

    def busy(self) -> bool:
        return self.inflight > 0 or self.out.busy() or self.albums.pending()


class BotDrainImpl:
    """BotDrain: flushes the bot's own buffers so tests never wait in real time."""

    def __init__(self, runtime: BotRuntime) -> None:
        self._rt = runtime

    async def drain(self) -> None:
        rt = self._rt
        while True:
            rt.out.flush_all()
            if (
                rt.inflight == rt.albums.waiting()
            ):  # only album leaders wait: every part has arrived
                rt.albums.close_all()
            await asyncio.sleep(0)
            if not rt.busy():
                return
            await asyncio.sleep(0.001)
