"""The care package on a migrated temporary SQLite file, wired through the real services and engine.

`services.register` and `engine.register` (with `engine.care_windows` present, `engine.nudge_planning` hidden from
sub-package discovery) give Inventory, Care, Health, Tasks and the real `Engine.window_for`; `care.register` gives the
CareAdvisor under test. Species knowledge is a `ProfileBook`; light, weather, the intelligence protocol and the
urgent-alert entry point are the scripted stubs of `tests/care/stubs.py`.
"""

from __future__ import annotations

import importlib
import importlib.util
import shutil
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from aiogram import Bot, Dispatcher
from fastapi import FastAPI

import plantnurse.engine as engine_package
from plantnurse.care import register as register_care
from plantnurse.care.advisor import CareAdvisorImpl
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container, Database, Heartbeats, JobRegistry
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.ai import PlantIntelligence, SpeciesKnowledge, Translations
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    Compass8,
    Drainage,
    GrowingMedium,
    HeightPreset,
    IssueKey,
    ObstructionPreset,
    PestType,
    PlantStatus,
    PotSize,
    ProfileSource,
    Railing,
    ReadingLevel,
    Role,
    RoomKind,
    StatusSource,
    Wall,
    WateringSensitivity,
    WindowSizePreset,
)
from plantnurse.domain.ids import DiagnosisId, PlantId, RoomId, SpeciesKey
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.nudges import UrgentAlerts
from plantnurse.domain.services import (
    Care,
    CareInput,
    DiagnosisCause,
    DiagnosisContent,
    Health,
    Inventory,
    NewPlant,
    PlacementInput,
    PlantFactsUpdate,
    ReadingInput,
    RoomGeometry,
    Tasks,
    Users,
    WindowInput,
)
from plantnurse.engine import register as register_engine
from plantnurse.events import EventBus
from plantnurse.services import register as register_services
from tests.care.stubs import StubAlerts, StubIntelligence, StubLight, StubWeather
from tests.fakes.ai_routes import FakeTranslations
from tests.fakes.engine import GENERIC_PROFILE, ProfileBook

START = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)  # 06:00 in Berlin
ZONE = "Europe/Berlin"
BERLIN = ZoneInfo(ZONE)
DAY = timedelta(days=1)
HIDDEN = "plantnurse.engine.nudge_planning"  # T37's half-written package: never discovered here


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


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    data = tmp_path_factory.mktemp("template") / "data"
    settings = make_settings(data)
    upgrade_to_head(settings, ManualClock(START))
    return settings.db_path


def _discovery() -> Any:
    def find_spec(name: str) -> object | None:
        return None if name == HIDDEN else importlib.util.find_spec(name)

    return SimpleNamespace(
        util=SimpleNamespace(find_spec=find_spec), import_module=importlib.import_module
    )


@dataclass
class CareWorld:
    clock: ManualClock
    db: Database
    container: Container
    advisor: CareAdvisorImpl
    book: ProfileBook
    light: StubLight
    weather: StubWeather
    ai: StubIntelligence
    alerts: StubAlerts
    translations: FakeTranslations
    admin: Actor
    helper: Actor
    inventory: Inventory
    care: Care
    health: Health
    tasks: Tasks
    _rooms: dict[Any, RoomId] = field(default_factory=dict)
    _n: int = 0

    @property
    def today(self) -> date:
        return self.clock.now().astimezone(BERLIN).date()

    def set_today(self, day: date, at: time = time(9, 0)) -> None:
        self.clock.set(datetime.combine(day, at, tzinfo=BERLIN))

    def advance(self, **delta: float) -> None:
        self.clock.advance(timedelta(**delta))

    async def drain(self) -> None:
        await self.container.events.drain()

    async def room(self, outdoor: bool = False, *, airing: bool | None = None) -> RoomId:
        key = (outdoor, airing)
        if key not in self._rooms:
            if outdoor:
                room = await self.inventory.quick_outdoor(
                    self.admin, "Balcony", Compass8.s, False, Railing.none
                )
            elif airing is None:
                room = await self.inventory.quick_room(
                    self.admin, "Room", Compass8.s,
                    window=WindowSizePreset.medium, obstruction=ObstructionPreset.open_sky,
                )  # fmt: skip
            else:
                room = await self.inventory.create_room(
                    self.admin, self._geometry("Airing room", airing)
                )
            self._rooms[key] = room.id
        return self._rooms[key]

    @staticmethod
    def _geometry(name: str, airing: bool) -> RoomGeometry:
        return RoomGeometry(
            name=name, kind=RoomKind.indoor, width_m=4.0, depth_m=4.0, height_m=2.5, rotation_deg=0.0,
            windows=(
                WindowInput(
                    wall=Wall.A, offset_m=1.0, width_m=1.5, height_m=1.4, sill_m=0.8, opens_for_airing=airing
                ),
            ),
        )  # fmt: skip

    async def plant(
        self,
        *,
        medium: GrowingMedium = GrowingMedium.soil,
        sensitivity: WateringSensitivity | None = WateringSensitivity.average,
        pot_size: PotSize = PotSize.medium,
        pot_diameter_cm: float | None = None,
        pot_height_cm: float | None = None,
        drainage: Drainage = Drainage.yes,
        saucer: bool | None = None,
        canopy_width_m: float | None = None,
        crown_rot_prone: bool = False,
        water_quality_sensitive: bool = False,
        species_known: bool = True,
        new_to_home_on: date | None = None,
        status: PlantStatus = PlantStatus.healthy,
        outdoor: bool = False,
        room_id: RoomId | None = None,
        near_radiator: bool = False,
    ) -> PlantId:
        self._n += 1
        key = SpeciesKey(f"arranged species {self._n}") if species_known else None
        plant = await self.inventory.create_plant(
            self.admin,
            NewPlant(
                room_id=room_id or await self.room(outdoor),
                species_key=key,
                species_name=f"Arranged {self._n}" if key else None,
                medium=medium,
                pot_size=pot_size,
                drainage=drainage,
                new_to_home_on=new_to_home_on,
                near_radiator=near_radiator,
            ),
        )
        if key is not None and sensitivity is not None:  # no profile stored: the unknown class
            self.book.put(
                GENERIC_PROFILE.model_copy(
                    update={
                        "species_key": key,
                        "crown_rot_prone": crown_rot_prone,
                        "water_quality_sensitive": water_quality_sensitive,
                        "watering_sensitivity": sensitivity,
                        "reviewed": True,
                        "source": ProfileSource.seed,
                    }
                )
            )
        facts: dict[str, Any] = {}
        if pot_diameter_cm is not None:
            facts["pot_diameter_cm"] = pot_diameter_cm
        if pot_height_cm is not None:
            facts["pot_height_cm"] = pot_height_cm
        if saucer is not None:
            facts["saucer"] = saucer
        if facts:
            await self.inventory.update_facts(self.admin, plant.id, PlantFactsUpdate(**facts))
        if canopy_width_m is not None:
            await self.inventory.set_height(
                self.admin, plant.id, HeightPreset.table, canopy_width_m=canopy_width_m
            )
        if status is not PlantStatus.healthy:
            await self.set_status(plant.id, status)
        return plant.id

    async def place(
        self,
        plant_id: PlantId,
        room_id: RoomId,
        x: float | None,
        y: float | None,
        *,
        preset: HeightPreset = HeightPreset.table,
        at: datetime | None = None,
    ) -> None:
        await self.inventory.place(
            self.admin,
            plant_id,
            PlacementInput(room_id=room_id, x_m=x, y_m=y, height_preset=preset, effective_from=at),
        )

    async def set_status(self, plant_id: PlantId, status: PlantStatus) -> None:
        await self.health.set_status(
            self.admin, plant_id, status, reason="arranged", source=StatusSource.admin
        )

    async def diagnose(
        self,
        plant_id: PlantId,
        *,
        issue_key: IssueKey = IssueKey.other,
        pest_type: PestType | None = None,
        **content: Any,
    ) -> DiagnosisId:
        body = {
            "summary": "Arranged diagnosis.",
            "causes": (
                DiagnosisCause(issue=issue_key, label=issue_key.value, evidence="arranged"),
            ),
            "actions": (),
            "do_not": (),
            "issue_key": issue_key,
            "pest_type": pest_type,
            "risks_noticed": (),
            "suggested_status": None,
            "follow_up": None,
            "staged_plan": None,
            **content,
        }
        return (
            await self.health.record_diagnosis(
                SYSTEM, plant_id, DiagnosisContent(**body), analysis_id=None
            )
        ).id

    async def reading(
        self, plant_id: PlantId, kind: CheckKind, level: ReadingLevel, when: datetime
    ) -> None:
        back = self.clock.now()
        self.clock.set(when)
        try:
            await self.care.record_reading(
                self.admin, plant_id, ReadingInput(check_kind=kind, level=level, happened_at=when)
            )
        finally:
            self.clock.set(back)

    async def watering(self, plant_id: PlantId, when: datetime) -> None:
        back = self.clock.now()
        self.clock.set(when)
        try:
            await self.care.log_care(
                self.admin, plant_id, CareInput(kind=CareKind.water, happened_at=when)
            )
        finally:
            self.clock.set(back)

    async def kinds(self, plant_id: PlantId, *kinds: Any) -> list[Any]:
        await self.drain()
        return [
            o for o in await self.tasks.open_for_plant(plant_id) if not kinds or o.kind in kinds
        ]


@pytest.fixture
async def world(
    tmp_path: Path,
    template_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[CareWorld]:
    monkeypatch.setattr(engine_package, "importlib", _discovery())
    data = tmp_path / "data"
    data.mkdir()
    settings = make_settings(data)
    shutil.copy(template_db, settings.db_path)
    clock = ManualClock(START)
    db = Database(settings)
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
    book, light, weather, alerts = ProfileBook(), StubLight(clock), StubWeather(clock), StubAlerts()
    container.provide(SpeciesKnowledge, cast(Any, book))
    container.provide(Light, cast(Any, light))
    container.provide(Weather, cast(Any, weather))
    container.provide(UrgentAlerts, cast(Any, alerts))
    translations = FakeTranslations(
        cast(Any, None)
    )  # the fake keeps its world for nothing it uses here
    container.provide(Translations, cast(Any, translations))
    with container.registering():
        register_services(container)
        register_engine(container)
        register_care(container)
    health = container.get(Health)
    ai = StubIntelligence(health)
    container.provide(PlantIntelligence, cast(Any, ai))
    for hook in container.startup_hooks:
        await hook()
    users = container.get(Users)
    admin = member_actor((await users.admin()).id, Role.admin)
    invite = await users.create_invite(admin)
    anna = await users.redeem_invite(invite.code, 100002, "Anna")
    advisor = cast(CareAdvisorImpl, container.get(CareAdvisor))
    yield CareWorld(
        clock=clock, db=db, container=container, advisor=advisor, book=book, light=light,
        weather=weather, ai=ai, alerts=alerts, translations=translations, admin=admin,
        helper=member_actor(anna.id, Role.helper),
        inventory=container.get(Inventory), care=container.get(Care), health=health,
        tasks=container.get(Tasks),
    )  # fmt: skip
    await db.close()
