"""The engine on a migrated temporary SQLite file, wired through the real services.

`services.register` gives Care, Health, Notes, Tasks and Inventory; `engine.register` the engine. The
species classes come from a `ProfileBook` (the fake species knowledge) and the advisor is a scripted
stub: tests decide what it answers, when and how many calls it sees.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from aiogram import Bot, Dispatcher
from fastapi import FastAPI
from sqlalchemy import select

import plantnurse.engine as engine_package
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import (
    Container,
    Database,
    Heartbeats,
    JobFn,
    JobRegistry,
    Schedule,
    WakeFn,
)
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.ai import AdvisorFailure, DecisionAdvisor, DecisionProposal, SpeciesKnowledge
from plantnurse.domain.engine import Decision, Engine, EvaluationState
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    Compass8,
    DecisionAction,
    GrowingMedium,
    LastWateringBand,
    ObstructionPreset,
    PlantStatus,
    ProfileSource,
    Railing,
    ReadingLevel,
    Role,
    StatusSource,
    TaskKind,
    TaskOrigin,
    Urgency,
    WateringSensitivity,
    WindowSizePreset,
)
from plantnurse.domain.ids import (
    AiCallId,
    CareEntryId,
    DecisionId,
    MemberId,
    OccurrenceId,
    PlantId,
    ReadingId,
    RoomId,
    SpeciesKey,
)
from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.domain.services import (
    Care,
    CareInput,
    Health,
    Household,
    Inventory,
    NewOccurrence,
    NewPlant,
    Occurrence,
    ReadingInput,
    SettingsUpdate,
    Tasks,
    Users,
)
from plantnurse.engine import register as register_engine
from plantnurse.engine.decisions.store import DecisionStoreImpl
from plantnurse.engine.evaluation.engine import EngineImpl
from plantnurse.engine.evaluation.jobs import EvaluationJobs
from plantnurse.events import Event, EventBus, event_class
from plantnurse.services import register as register_services
from tests.fakes.engine import GENERIC_PROFILE, ProfileBook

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


def proposal(state: EvaluationState, **changes: Any) -> DecisionProposal:
    """An in-range proposal for the state's plant (water now, review in a week); override by keyword."""
    fields: dict[str, Any] = {
        "kind": "proposal",
        "plant_id": state.plant_id,
        "local_date": state.local_date,
        "plant_revision": state.plant_revision,
        "care_state_revision": state.care_state_revision,
        "action": DecisionAction.water,
        "due_in_days": 0,
        "urgency": Urgency.routine,
        "amount_ml": None,
        "technique_hint": None,
        "reason": "Looks dry.",
        "confidence": 0.8,
        "review_in_days": 7,
        "extra_tasks": (),
        "status_suggestion": None,
        "question": None,
        "clamped_fields": (),
        "served_model": "test",
        "fallback_served": False,
        "ai_call_id": AiCallId(1),
    }
    return DecisionProposal(**{**fields, **changes})


class ScriptedAdvisor:
    """DecisionAdvisor stub. `reply` decides each answer; `calls` records every state it saw."""

    def __init__(self) -> None:
        self.calls: list[tuple[PlantId, datetime]] = []
        self.states: list[EvaluationState] = []
        self.reply: Callable[[EvaluationState], DecisionProposal | AdvisorFailure] = lambda s: (
            proposal(s)
        )
        self.unavailable = False
        self.during: Callable[[EvaluationState], Awaitable[None]] | None = None
        self.gate: asyncio.Event | None = None
        self.delay = 0.0
        self.running = 0
        self.max_running = 0
        self.started: list[PlantId] = []
        self.finished: list[PlantId] = []
        self.clock: ManualClock | None = None

    async def advise(self, state: EvaluationState) -> DecisionProposal | AdvisorFailure:
        assert self.clock is not None
        self.calls.append((state.plant_id, self.clock.now()))
        self.states.append(state)
        self.started.append(state.plant_id)
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        try:
            if self.during is not None:
                await self.during(state)
            if self.gate is not None:
                await self.gate.wait()
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.unavailable:
                return AdvisorFailure(
                    kind="failure",
                    plant_id=state.plant_id,
                    local_date=state.local_date,
                    reason="unavailable",
                    refusal_category=None,
                    ai_call_id=None,
                )
            return self.reply(state)
        finally:
            self.running -= 1
            self.finished.append(state.plant_id)


@dataclass
class EngineWorld:
    settings: Settings
    clock: ManualClock
    db: Database
    container: Container
    engine: EngineImpl
    store: DecisionStoreImpl
    jobs: EvaluationJobs
    book: ProfileBook
    advisor: ScriptedAdvisor
    admin: Actor
    helper: Actor
    inventory: Inventory
    care: Care
    health: Health
    tasks: Tasks
    _rooms: dict[bool, RoomId] = field(default_factory=dict)
    _n: int = 0

    @property
    def today(self) -> date:
        return self.clock.now().astimezone(ZoneInfo(ZONE)).date()

    async def events(self, event_type: str) -> list[Any]:
        stmt = select(OutboxRow).where(OutboxRow.event_type == event_type).order_by(OutboxRow.id)
        async with self.db.session() as session:
            rows = [
                (r.id, r.payload, r.emitted_at) for r in (await session.execute(stmt)).scalars()
            ]
        cls: type[Event] = event_class(event_type)
        return [
            cls.model_validate({**json.loads(payload), "event_id": rid, "occurred_at": at})
            for rid, payload, at in rows
        ]

    async def drain(self) -> None:
        await self.container.events.drain()

    async def room(self, outdoor: bool = False) -> RoomId:
        if outdoor not in self._rooms:
            if outdoor:
                room = await self.inventory.quick_outdoor(
                    self.admin, "Balcony", Compass8.s, False, Railing.none
                )
            else:
                room = await self.inventory.quick_room(
                    self.admin,
                    "Room",
                    Compass8.s,
                    window=WindowSizePreset.medium,
                    obstruction=ObstructionPreset.open_sky,
                )
            self._rooms[outdoor] = room.id
        return self._rooms[outdoor]

    async def new_plant(
        self,
        *,
        medium: GrowingMedium = GrowingMedium.soil,
        sensitivity: WateringSensitivity | None = WateringSensitivity.average,
        status: PlantStatus = PlantStatus.healthy,
        outdoor: bool = False,
        **facts: Any,
    ) -> PlantId:
        self._n += 1
        key = SpeciesKey(f"arranged class {self._n}") if sensitivity is not None else None
        plant = await self.inventory.create_plant(
            self.admin,
            NewPlant(
                room_id=await self.room(outdoor),
                medium=medium,
                species_key=key,
                species_name=f"Arranged {self._n}" if key is not None else None,
                **facts,
            ),
        )
        if key is not None and sensitivity is not None:
            self.book.put(
                GENERIC_PROFILE.model_copy(
                    update={
                        "species_key": key,
                        "watering_sensitivity": sensitivity,
                        "reviewed": True,
                        "source": ProfileSource.seed,
                    }
                )
            )
        if status is not PlantStatus.healthy:
            await self.health.set_status(
                self.admin, plant.id, status, reason="arranged", source=StatusSource.admin
            )
        return plant.id

    async def _at(self, recorded_at: datetime) -> None:
        self.clock.set(recorded_at)

    async def reading(
        self,
        plant_id: PlantId,
        check_kind: CheckKind,
        level: ReadingLevel,
        *,
        happened_at: datetime,
        recorded_at: datetime,
    ) -> ReadingId:
        back = self.clock.now()
        self.clock.set(recorded_at)
        try:
            done = await self.care.record_reading(
                self.admin,
                plant_id,
                ReadingInput(check_kind=check_kind, level=level, happened_at=happened_at),
            )
        finally:
            self.clock.set(back)
        return done.reading.id

    async def watering(
        self,
        plant_id: PlantId,
        *,
        happened_at: datetime,
        recorded_at: datetime,
        origin: CareOrigin = CareOrigin.app,
    ) -> CareEntryId:
        back = self.clock.now()
        if origin is CareOrigin.intake:  # the band nearest to its age, counted from now
            age = (back - happened_at).days
            band = (
                LastWateringBand.today
                if age < 2
                else LastWateringBand.few_days
                if age < 5
                else LastWateringBand.about_week
                if age < 10
                else LastWateringBand.longer
            )
            entry = await self.care.log_intake_watering(self.admin, plant_id, band)
            assert entry is not None
            return entry.id
        medium = (await self.inventory.plant(plant_id)).medium
        kind = {
            GrowingMedium.clay_pebbles_reservoir: CareKind.refill,
            GrowingMedium.water_culture: CareKind.water_change,
        }.get(medium, CareKind.water)
        self.clock.set(recorded_at)
        try:
            done = await self.care.log_care(
                self.admin, plant_id, CareInput(kind=kind, happened_at=happened_at)
            )
        finally:
            self.clock.set(back)
        return done.entry.id

    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind,
        due_on: date,
        *,
        origin: TaskOrigin = TaskOrigin.decision,
    ) -> OccurrenceId:
        self._n += 1
        occ = await self.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=origin,
                due_on=due_on,
                earliest_on=due_on,
                latest_on=due_on,
                idempotency_key=f"arranged:{self._n}",
            ),
        )
        return occ.id

    async def resolve(self, occurrence_id: OccurrenceId) -> MemberId:
        await self.tasks.cancel(self.admin, occurrence_id, reason="arranged")
        assert self.admin.member_id is not None
        return self.admin.member_id

    async def store_decision(self, decision: Decision) -> DecisionId:
        """Store a decision as the engine would: the plant's current hash and revisions."""
        plant = await self.inventory.plant(decision.plant_id)
        stored = await self.store.add(
            decision.model_copy(
                update={
                    "input_hash": await self.engine.input_hash(decision.plant_id),
                    "plant_revision": plant.revision,
                    "care_state_revision": plant.care_state_revision,
                }
            )
        )
        return stored.id


class Arrange:
    """The arrange hooks of the engine suites (EngineArrange, CompletionArrange, DecisionArrange)."""

    def __init__(self, world: EngineWorld) -> None:
        self.w = world

    async def plant(
        self,
        *,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        status: PlantStatus,
        outdoor: bool = False,
    ) -> PlantId:
        return await self.w.new_plant(
            medium=medium, sensitivity=sensitivity, status=status, outdoor=outdoor
        )

    async def reading(
        self,
        plant_id: PlantId,
        check_kind: CheckKind,
        level: ReadingLevel,
        *,
        happened_at: datetime,
        recorded_at: datetime,
    ) -> ReadingId:
        return await self.w.reading(
            plant_id, check_kind, level, happened_at=happened_at, recorded_at=recorded_at
        )

    async def watering(
        self,
        plant_id: PlantId,
        *,
        happened_at: datetime,
        recorded_at: datetime,
        origin: CareOrigin = CareOrigin.app,
    ) -> CareEntryId:
        return await self.w.watering(
            plant_id, happened_at=happened_at, recorded_at=recorded_at, origin=origin
        )

    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind,
        due_on: date,
        *,
        origin: TaskOrigin = TaskOrigin.decision,
    ) -> OccurrenceId:
        return await self.w.occurrence(plant_id, kind, due_on, origin=origin)

    async def resolve(self, occurrence_id: OccurrenceId) -> MemberId:
        return await self.w.resolve(occurrence_id)

    async def snooze(self, occurrence_id: OccurrenceId, until: date) -> None:
        await self.w.tasks.snooze(self.w.admin, occurrence_id, until)

    async def open_of(self, plant_id: PlantId, kind: TaskKind) -> tuple[Occurrence, ...]:
        await self.w.drain()  # the engine's subscribers create the next chore
        found = [o for o in await self.w.tasks.open_for_plant(plant_id) if o.kind is kind]
        return tuple(sorted(found, key=lambda o: (o.due_on, o.id)))

    async def admin(self) -> Actor:
        return self.w.admin

    async def store(self, decision: Decision) -> DecisionId:
        return await self.w.store_decision(decision)


class JobArrange:
    """JobRunnerArrange: jobs go to the runner's own registry; settings and zone to Household."""

    def __init__(self, world: EngineWorld, registry: JobRegistry) -> None:
        self.world = world
        self.registry = registry

    def add(
        self,
        name: str,
        schedule: Schedule,
        after: Sequence[str],
        fn: JobFn,
        *,
        wake: WakeFn | None = None,
    ) -> None:
        self.registry.add(name, schedule, after, fn, wake=wake)

    async def set_setting(self, name: str, value: time) -> None:
        await self.world.container.get(Household).update_settings(
            self.world.admin, SettingsUpdate(**{name: value})
        )

    async def set_time_zone(self, tz: str) -> None:
        await self.world.container.get(Household).set_location(
            self.world.admin,
            GeocodeCandidate(
                city="Testville",
                region=None,
                country=None,
                country_code=None,
                latitude=40.0,
                longitude=10.0,
                elevation_m=10.0,
                time_zone=tz,
            ),
        )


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
    return container


async def build_world(tmp_path: Path, template_db: Path, manual_clock: ManualClock) -> EngineWorld:
    data = tmp_path / "data"
    data.mkdir()
    settings = make_settings(data)
    shutil.copy(template_db, settings.db_path)
    db = Database(settings)
    container = build_container(settings, manual_clock, db)
    book = ProfileBook()
    advisor = ScriptedAdvisor()
    advisor.clock = manual_clock
    container.provide(SpeciesKnowledge, cast(Any, book))
    container.provide(DecisionAdvisor, cast(Any, advisor))
    with container.registering():
        register_services(container)
        register_engine(container)
    for hook in container.startup_hooks:
        await hook()
    users = container.get(Users)
    admin = member_actor((await users.admin()).id, Role.admin)
    invite = await users.create_invite(admin)
    anna = await users.redeem_invite(invite.code, 100002, "Anna")
    engine = cast(EngineImpl, container.get(Engine))
    return EngineWorld(
        settings=settings,
        clock=manual_clock,
        db=db,
        container=container,
        engine=engine,
        store=engine.store,
        jobs=EvaluationJobs(container, engine),
        book=book,
        advisor=advisor,
        admin=admin,
        helper=member_actor(anna.id, Role.helper),
        inventory=container.get(Inventory),
        care=container.get(Care),
        health=container.get(Health),
        tasks=container.get(Tasks),
    )


def fake_importlib(present: tuple[str, ...], registered: list[tuple[str, Container]]) -> Any:
    """Stands in for the importlib that engine.register uses to find its sub-packages: exactly the
    names in `present` exist, whatever is on disk."""

    def find_spec(name: str) -> object | None:
        return object() if name in present else None

    def import_module(name: str) -> object:
        return SimpleNamespace(register=lambda container: registered.append((name, container)))

    return SimpleNamespace(util=SimpleNamespace(find_spec=find_spec), import_module=import_module)


@pytest.fixture
async def engine_world(
    tmp_path: Path, template_db: Path, manual_clock: ManualClock
) -> AsyncIterator[EngineWorld]:
    """The engine with whatever sub-packages exist on disk (T35, T37): their tests build on this."""
    world = await build_world(tmp_path, template_db, manual_clock)
    yield world
    await world.db.close()


@pytest.fixture
async def bare_world(
    tmp_path: Path,
    template_db: Path,
    manual_clock: ManualClock,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[EngineWorld]:
    """The engine alone: engine.care_windows and engine.nudge_planning hidden from discovery, so
    T30's own pipeline is tested whichever sub-packages exist."""
    monkeypatch.setattr(engine_package, "importlib", fake_importlib((), []))
    world = await build_world(tmp_path, template_db, manual_clock)
    yield world
    await world.db.close()
