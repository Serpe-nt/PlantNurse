"""Fixtures of the T25 tests: the real diagnosis, rescue and dossier code on a migrated SQLite database, the
shared fake Claude client behind the real gateway, and the services, engine, light and weather fakes.

The services fakes keep their plants in memory while `dossiers` and `analyses` have foreign keys to the real
`plants` table, so `Rig.plant` writes a mirror row with the same ID (in production the one table is shared).
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

import pytest
from PIL import Image
from sqlalchemy import func, select

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.deletion import Deletion
from plantnurse.ai.diagnose import Diagnoser
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.intelligence import SECOND_OPINION_DAYS, SqlPlantIntelligence
from plantnurse.ai.late import Late
from plantnurse.ai.rescue import RescuePlanner
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.db.models.ai import AnalysisRow
from plantnurse.db.models.services import PlantRow, UserRow
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CheckKind,
    Compass8,
    ObstructionPreset,
    PhotoSource,
    PlantStatus,
    ReadingLevel,
    ReadingMeaning,
    Role,
    StatusSource,
    WindowSizePreset,
)
from plantnurse.domain.ids import AttachmentId, PlantId, RoomId, SpeciesKey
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
)
from tests.fakes.claude_client import FakeClaudeClient, ok
from tests.fakes.factories_edges import species_output
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import FakeWorld


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (3000, 2000)) -> bytes:
    """A solid picture, larger than 2576 px so the stored copy differs from the original."""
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
    ) -> None:
        self.db = db
        self.clock = clock
        self.world = world
        self.fake = fake
        self.gateway = gateway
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
            Engine: world.engine,
            SpeciesKnowledge: world.profiles,
            CareAdvisor: world.advisor,
            Light: self.light,
            Weather: self.weather,
        }
        self.provided = provided
        self.ports = Ports(lambda t: provided[t], lambda t: t in provided)
        self.analyses = Analyses(db, clock)
        self.late = Late(self.analyses)
        self.dossiers = Dossiers(db=db, clock=clock, ports=self.ports)
        self.diagnoser = Diagnoser(
            gateway=gateway,
            analyses=self.analyses,
            late=self.late,
            dossiers=self.dossiers,
            ports=self.ports,
            clock=clock,
        )
        self.rescuer = RescuePlanner(
            gateway=gateway,
            analyses=self.analyses,
            late=self.late,
            dossiers=self.dossiers,
            ports=self.ports,
            clock=clock,
            second_opinion_days=SECOND_OPINION_DAYS,
        )
        self.deletion = Deletion(analyses=self.analyses, dossiers=self.dossiers)
        self.intelligence = SqlPlantIntelligence(
            identifier=lambda: cast(Any, None),
            diagnoser=self.diagnoser,
            rescuer=self.rescuer,
            dossiers=self.dossiers,
        )
        self.admin: Actor = None  # type: ignore[assignment]
        self.user_id = 0
        self.room: RoomId = None  # type: ignore[assignment]
        self.other_room: RoomId = None  # type: ignore[assignment]
        self._photos = 0

    async def start(self) -> Rig:
        self.admin = await self.world.admin()
        async with self.db.transaction() as session:
            for member_id, role in ((1, Role.admin), (2, Role.helper), (3, Role.helper)):
                session.add(  # the members of tests.fakes.ai_routes: the ledger's member FK needs real rows
                    UserRow(
                        id=member_id,
                        telegram_user_id=7000 + member_id,
                        display_name=f"Member {member_id}",
                        role=role,
                        joined_at=datetime(2026, 12, 1, 5, 0, tzinfo=UTC),
                    )
                )
        self.user_id = 1
        inventory = self.services.inventory
        self.room = (
            await inventory.quick_room(
                self.admin,
                "Living room",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
            )
        ).id
        self.other_room = (
            await inventory.quick_room(
                self.admin,
                "Hallway",
                Compass8.n,
                window=WindowSizePreset.small,
                obstruction=ObstructionPreset.partly_blocked,
            )
        ).id
        return self

    async def plant(
        self,
        nickname: str = "Fern",
        *,
        species_key: str | None = None,
        status: PlantStatus = PlantStatus.stressed,
        **facts: Any,
    ) -> PlantId:
        """A plant in the fakes and its mirror row. Stressed by default: a rescue plan needs an open episode."""
        plant = await self.services.inventory.create_plant(
            self.admin,
            NewPlant(
                room_id=self.room,
                nickname=nickname,
                species_key=None if species_key is None else SpeciesKey(species_key),
                **facts,
            ),
        )
        async with self.db.transaction() as session:
            session.add(
                PlantRow(
                    id=int(plant.id),
                    nickname=nickname,
                    added_by=self.user_id,
                    added_at=datetime(2026, 12, 1, 5, 0, tzinfo=UTC),
                )
            )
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

    async def reading(self, plant_id: PlantId, meaning: ReadingMeaning) -> None:
        level = {
            ReadingMeaning.ready: ReadingLevel.dry,
            ReadingMeaning.not_ready: ReadingLevel.moist,
            ReadingMeaning.veto: ReadingLevel.wet,
        }[meaning]
        await self.services.care.record_reading(
            self.admin, plant_id, ReadingInput(check_kind=CheckKind.finger_depth, level=level)
        )

    async def analysis_count(self) -> int:
        async with self.db.session() as session:
            return int(
                (await session.execute(select(func.count()).select_from(AnalysisRow))).scalar_one()
            )

    async def species_profile(self) -> None:
        """One stored species profile: shared knowledge that a plant purge must leave."""
        species = SqlSpeciesKnowledge(db=self.db, gateway=self.gateway, clock=self.clock)
        self.fake.script("species_profile", ok(species_output()))
        await species.get_or_create("Monstera deliciosa")

    def calls(self, route: str) -> int:
        return self.fake.calls(route)


@pytest.fixture
async def rig(
    db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    fake: FakeClaudeClient,
    gateway: Gateway,
) -> Rig:
    return await Rig(db, manual_clock, fake_services, fake, gateway).start()


Scripter = Callable[..., None]
