"""Fixtures of the T36 tests: the real decision advisor, photo comparer and weekly reviewer on a migrated SQLite
database, the shared fake Claude client behind the real gateway, and the services, engine, light and weather fakes.

The services fakes keep their plants in memory while `dossiers` and `analyses` have foreign keys to the real
`plants` table, so `Rig.plant` writes a mirror row with the same ID (in production the one table is shared).
"""

from __future__ import annotations

import io
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import func, select

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.compare import PhotoComparer
from plantnurse.ai.decision import SqlDecisionAdvisor
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.late import Late
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.db.models.ai import AnalysisRow
from plantnurse.db.models.services import PlantRow, UserRow
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SpeciesKnowledge, WeeklyReviewOutput
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine, EvaluationState
from plantnurse.domain.enums import (
    CheckKind,
    Compass8,
    ObstructionPreset,
    PhotoSource,
    PlantStatus,
    ReadingLevel,
    ReadingMeaning,
    ReviewTrend,
    Role,
    StatusSource,
    ViewType,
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
    WeeklyReview,
)
from plantnurse.state import StateHandle
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import FakeWorld


def jpeg(color: tuple[int, int, int], size: tuple[int, int] = (2000, 1500)) -> bytes:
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
        state: StateHandle,
    ) -> None:
        self.db = db
        self.clock = clock
        self.world = world
        self.fake = fake
        self.gateway = gateway
        self.state = state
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
        self.ports = Ports(lambda t: provided[t], lambda t: t in provided)
        self.analyses = Analyses(db, clock)
        self.late = Late(self.analyses)
        self.dossiers = Dossiers(db=db, clock=clock, ports=self.ports)
        self.advisor = SqlDecisionAdvisor(gateway=gateway, dossiers=self.dossiers)
        self.comparer = PhotoComparer(
            gateway=gateway,
            analyses=self.analyses,
            late=self.late,
            dossiers=self.dossiers,
            ports=self.ports,
        )
        self.cancelled: list[str] = []
        self.reviewer = self.reviewer_in("direct")
        self.admin: Actor = None  # type: ignore[assignment]
        self.room: RoomId = None  # type: ignore[assignment]
        self._photos = 0

    def reviewer_in(self, mode: str) -> WeeklyReviewer:
        async def cancel(batch_id: str) -> None:
            self.cancelled.append(batch_id)

        return WeeklyReviewer(
            gateway=self.gateway,
            analyses=self.analyses,
            late=self.late,
            dossiers=self.dossiers,
            ports=self.ports,
            clock=self.clock,
            db=self.db,
            state=self.state,
            cancel=cancel,
            mode=mode,  # type: ignore[arg-type]
        )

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
        self.room = (
            await self.services.inventory.quick_room(
                self.admin,
                "Living room",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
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
        """A plant in the fakes and its mirror row. Stressed by default: the weekly review takes those."""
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
                    added_by=1,
                    added_at=datetime(2026, 12, 1, 5, 0, tzinfo=UTC),
                )
            )
        if status is not PlantStatus.healthy:
            await self.set_status(plant.id, status)
        return plant.id

    async def set_status(self, plant_id: PlantId, status: PlantStatus) -> None:
        await self.services.health.set_status(
            self.admin, plant_id, status, reason="arranged", source=StatusSource.admin
        )

    async def photo(
        self,
        plant_id: PlantId,
        view_type: ViewType = ViewType.unknown,
        color: tuple[int, int, int] | None = None,
    ) -> AttachmentId:
        self._photos += 1
        attachment = await self.services.photos.add(
            self.admin,
            plant_id,
            jpeg(color or (self._photos % 250, 120, 40)),
            source=PhotoSource.diagnosis,
            operation_id=f"op-{self._photos}",
            view_type=view_type,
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

    async def evaluation_state(self, plant_id: PlantId) -> EvaluationState:
        return await self.world.engine.evaluation_state(plant_id)

    async def analysis_count(self) -> int:
        async with self.db.session() as session:
            return int(
                (await session.execute(select(func.count()).select_from(AnalysisRow))).scalar_one()
            )

    def calls(self, route: str) -> int:
        return self.fake.calls(route)


@pytest.fixture
async def rig(
    db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    fake: FakeClaudeClient,
    gateway: Gateway,
    state: StateHandle,
) -> Rig:
    return await Rig(db, manual_clock, fake_services, fake, gateway, state).start()


def review_output(
    trend: ReviewTrend = ReviewTrend.improving, digest: str = "Recovering slowly."
) -> WeeklyReviewOutput:
    return WeeklyReviewOutput(
        review=WeeklyReview(
            trend=trend, working="Checking first.", change="Nothing yet.", status_suggestion=None
        ),
        health_digest=digest,
    )


Scripter = Callable[..., None]
Later = Callable[[], Awaitable[None]]
