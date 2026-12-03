"""Fixtures of the bot tests: the real bot package on the protocol fakes and the recording transport.

`harness` builds the app (bot package only), starts the real polling loop on the recording session and gives
helpers to enqueue updates, settle the pipeline and read the screen a member sees.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.types import InlineKeyboardButton, Update

from plantnurse.app import App, build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import (
    Chat,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    SpeciesKnowledge,
    SpeciesProfile,
)
from plantnurse.domain.ai import Router as PlantRouter
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import BotDrain
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import DecisionStore, Engine
from plantnurse.domain.enums import (
    Compass8,
    ObstructionPreset,
    TaskKind,
    TaskOrigin,
    Wall,
    WindowSizePreset,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import Light, RoomFrame, Weather, WindowFrame
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.render import Render
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    MessageMap,
    NewOccurrence,
    NewPlant,
    Notes,
    Occurrence,
    Photos,
    Tasks,
    Users,
)
from tests.bot.framework import shim
from tests.fakes.ai_routes import FakeAI, build_fake_ai
from tests.fakes.art import FakeArtLibrary
from tests.fakes.household import (
    ADMIN_TELEGRAM_ID,
    HELPER_TELEGRAM_ID,
    HouseholdIds,
    SpeciesPut,
    load_household,
)
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import FakeWorld
from tests.fakes.render import FakeRender
from tests.fakes.telegram import RecordedMessage, RecordingSession

ADMIN = ADMIN_TELEGRAM_ID
HELPER = HELPER_TELEGRAM_ID
STRANGER_ID = 777001


@dataclass
class Harness:
    app: App
    session: RecordingSession
    clock: ManualClock
    world: FakeWorld
    ids: HouseholdIds
    settings: Settings
    light: FakeLight
    ai: FakeAI
    issued: list[Update]  # every callback query the test sent

    @property
    def drain(self) -> BotDrain:
        return self.app.container.get(BotDrain)

    async def pump(self) -> None:
        """Let the polling loop pick up every queued update, then run the bot's buffers to idle."""
        for _ in range(3):
            while self.session._queue:  # noqa: ASYNC110 - the polling loop fetches in the background
                await asyncio.sleep(0.002)
            await asyncio.sleep(0.03)
            await self.drain.drain()

    def screen(self, user_id: int) -> RecordedMessage:
        """The newest message the bot sent to the member."""
        return [m for m in self.session.messages(user_id) if m.from_bot][-1]

    def buttons(self, user_id: int) -> list[InlineKeyboardButton]:
        return [b for row in self.screen(user_id).rows for b in row]

    def button(self, user_id: int, label: str) -> InlineKeyboardButton:
        found = [b for b in self.buttons(user_id) if label in b.text]
        assert found, f"no button {label!r} on {[b.text for b in self.buttons(user_id)]}"
        return found[0]

    def tap(self, user_id: int, label: str) -> Update:
        button = self.button(user_id, label)
        assert button.callback_data is not None
        return self.session.callback(user_id, self.screen(user_id).message_id, button.callback_data)

    async def tap_and_pump(self, user_id: int, label: str) -> None:
        self.tap(user_id, label)
        self.clock.advance(timedelta(seconds=2))  # past the callback throttle
        await self.pump()

    async def make_due(
        self, plant_key: str, kind: TaskKind = TaskKind.water, *, days_late: int = 0
    ) -> Occurrence:
        """An open occurrence for a canonical plant, due today (or days_late earlier)."""
        today = self.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date()
        due = today - timedelta(days=days_late)
        return await self.world.services.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=PlantId(self.ids[plant_key]),
                kind=kind,
                origin=TaskOrigin.recurrence,
                due_on=due,
                earliest_on=due,
                latest_on=due,
                idempotency_key=f"test:{plant_key}:{kind.value}:{days_late}",
            ),
        )

    async def arrange_light(self, plant_key: str) -> None:
        """Give the Light fake a located, placed plant under the canonical plant's ID.

        The fake numbers its own plants; setting its counter makes the IDs agree (test-only coupling).
        """
        arrange = self.light.arrange
        await arrange.set_location(52.52, 13.41, 34.0, "Europe/Berlin")
        room = await arrange.room(
            RoomFrame(width_m=3.0, depth_m=4.0, height_m=2.5, rotation_deg=0.0),
            [WindowFrame(wall=Wall.A, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.9)],
        )
        self.light._next_id = self.ids[plant_key] - 1
        assert await arrange.plant(room, 1.5, 2.0, 0.6) == self.ids[plant_key]
        await arrange.weather_ready()

    async def add_plants(self, names: list[str]) -> None:
        """Plants in one new room, for list tests (use with household=False)."""
        admin = await self.world.admin()
        inventory = self.world.services.inventory
        room = await inventory.quick_room(
            admin,
            "Test room",
            Compass8.s,
            window=WindowSizePreset.medium,
            obstruction=ObstructionPreset.open_sky,
        )
        for name in names:
            await inventory.create_plant(admin, NewPlant(room_id=room.id, nickname=name))

    def calls_of(self, kind: type) -> list[Any]:
        return [c for c in self.session.calls if isinstance(c, kind)]


@pytest.fixture
async def make_harness(
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    migrated_db: Settings,
    tmp_path: Path,
) -> AsyncIterator[Callable[..., Any]]:
    apps: list[App] = []
    harnesses: list[Harness] = []

    async def make(
        *,
        subpackages: list[str] | None = None,
        household: bool = True,
        **settings: Any,
    ) -> Harness:
        world = fake_services
        ai = build_fake_ai(manual_clock)
        ids = await _load(world, ai) if household else {}
        clock = manual_clock
        session = RecordingSession(clock)
        light = FakeLight(clock)
        data_dir = tmp_path / "fake-data"
        data_dir.mkdir(exist_ok=True)
        s = world.services
        overrides: dict[type[object], object] = {
            Users: s.users,
            Household: s.household,
            Inventory: s.inventory,
            Care: s.care,
            Health: s.health,
            Notes: s.notes,
            Tasks: s.tasks,
            Photos: s.photos,
            MessageMap: s.message_map,
            Engine: world.engine,
            DecisionStore: world.engine.decisions,
            NudgeStore: world.nudges,
            CareAdvisor: world.advisor,
            Light: light,
            Weather: FakeWeather(clock),
            PlantIntelligence: ai.intelligence,
            SpeciesKnowledge: ai.species,
            PhotoComparison: ai.comparison,
            Chat: ai.chat,
            PlantRouter: ai.router,
            LedgerQueries: ai.ledger,
            Render: FakeRender(clock, data_dir),
            ArtLibrary: FakeArtLibrary(clock, data_dir),
        }
        shim.SUBPACKAGES[:] = subpackages or []
        config = migrated_db.model_copy(update=settings) if settings else migrated_db
        app = build_app(
            config, clock, session, None, packages=["tests.bot.framework.shim"], overrides=overrides
        )
        apps.append(app)
        await app.prepare()
        await app.start(polling=True, scheduler=False, web=False)
        issued: list[Update] = []
        send_callback = session.callback

        def record(user_id: int, message_id: int, data: str) -> Update:
            update = send_callback(user_id, message_id, data)
            issued.append(update)
            return update

        session.callback = record  # type: ignore[method-assign]
        harness = Harness(app, session, clock, world, ids, config, light, ai, issued)
        harnesses.append(harness)
        return harness

    yield make
    for h in harnesses:  # every callback query in every test gets exactly one answer
        for update in h.issued:
            assert update.callback_query is not None
            answers = h.session.callback_answers(update.callback_query.id)
            assert len(answers) == 1, f"callback {update.update_id} answered {len(answers)} times"
    for app in apps:
        await app.stop()


@pytest.fixture
async def harness(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness()
    return h


class _Profiles:
    """Puts each canonical profile in every store: the engine fake reads one, the bot reads the other."""

    def __init__(self, *stores: SpeciesPut) -> None:
        self._stores = stores

    def put(self, profile: SpeciesProfile) -> None:
        for store in self._stores:
            store.put(profile)


async def _load(world: FakeWorld, ai: FakeAI) -> HouseholdIds:
    both = _Profiles(world.profiles, ai.species)
    return await load_household(world.services.bundle, await world.admin(), species=both)
