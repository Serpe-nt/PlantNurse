"""The nudge-planning world: the real services and engine on a temporary SQLite file, with
`engine.nudge_planning` registered by `engine.register`.

The nudge sink is a recording stand-in (the bot builds the real one, T40) and the care advisor a stub
(T34 is built separately); the species classes come from a `ProfileBook`. `NudgeWorld.canonical`
loads the canonical household the conformance suites expect.
"""

from __future__ import annotations

import shutil
from collections import deque
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, update

from plantnurse.clock import ManualClock, local_to_utc
from plantnurse.container import JobRunner
from plantnurse.db.models.core import OutboxRow
from plantnurse.db.models.services import HouseholdRow
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.ai import DecisionAdvisor, SpeciesKnowledge
from plantnurse.domain.care_advisor import CareAdvisor, PestProtocolView, ReportNotice, Technique
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    DecisionAction,
    DeliveryReason,
    Language,
    NudgeKind,
    Role,
    TaskKind,
    TaskOrigin,
    WateringMethod,
)
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId
from plantnurse.domain.nudges import (
    CareMessageContent,
    Delivery,
    DeliveryFailed,
    DeliveryOutcome,
    DeliverySent,
    Nudge,
    NudgeSink,
    NudgeStore,
    PageSent,
    UrgentAlertContent,
)
from plantnurse.domain.services import (
    Inventory,
    NewOccurrence,
    Tasks,
    Users,
)
from plantnurse.engine import register as register_engine
from plantnurse.engine.evaluation.engine import EngineImpl
from plantnurse.engine.evaluation.jobs import EvaluationJobs
from plantnurse.services import register as register_services
from tests.engine.conftest import (
    ZONE,
    EngineWorld,
    ScriptedAdvisor,
    build_container,
    make_settings,
    proposal,
)
from tests.fakes.engine import ProfileBook
from tests.fakes.household import load_household

BERLIN = ZoneInfo(ZONE)


class RecordingSink:
    """NudgeSink stand-in: records every (nudge, delivery) handed over and answers with one page per
    delivery, or with whatever `script` queued."""

    def __init__(self, world: NudgeWorld) -> None:
        self.world = world
        self.handed: list[tuple[Nudge, Delivery]] = []
        self._script: deque[DeliveryOutcome | Exception] = deque()
        self._message = 1000

    def script(self, outcome: DeliveryOutcome | Exception) -> None:
        self._script.append(outcome)

    async def deliver(self, nudge: Nudge, delivery: Delivery) -> DeliveryOutcome:
        self.handed.append((nudge, delivery))
        if self._script:
            out = self._script.popleft()
            if isinstance(out, Exception):
                raise out
            return out
        from tests.engine.nudge_planning.conftest import occurrences_of_content

        self._message += 1
        member = await self.world.w.container.get(Users).member(delivery.member_id)
        return DeliverySent(
            pages=(
                PageSent(
                    page_no=1,
                    chat_id=member.telegram_user_id,
                    message_id=self._message,
                    occurrence_ids=occurrences_of_content(nudge),
                ),
            )
        )

    def to(self, member_id: MemberId) -> list[Nudge]:
        return [n for n, d in self.handed if d.member_id == member_id]


def care_content(nudge: Nudge) -> CareMessageContent:
    assert isinstance(nudge.content, CareMessageContent)
    return nudge.content


def occurrences_of_content(nudge: Nudge) -> tuple[OccurrenceId, ...]:
    from plantnurse.engine.nudge_planning.content import occurrence_plants

    return tuple(o for o, _ in occurrence_plants(nudge.content))


class StubCareAdvisor:
    """What guarded_advice and planning read of the care advisor; the monthly report is settable."""

    def __init__(self) -> None:
        self.report: ReportNotice | None = None
        self.announced: list[str] = []

    async def standing_risks(self, plant_id: PlantId) -> tuple[object, ...]:
        return ()

    async def open_risks(self) -> tuple[object, ...]:
        return ()

    async def active_pest_protocol(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PestProtocolView | None:
        return None

    async def technique_for(self, plant_id: PlantId, *, lang: Language = Language.en) -> Technique:
        return Technique(
            plant_id=plant_id,
            method=WateringMethod.soak_and_drain,
            key="technique.soak_and_drain",
            amount_min_ml=400,
            amount_max_ml=650,
            amount_is_estimate=False,
            empty_saucer=True,
            text="About 400-650 ml, soak and drain.",
            notes=(),
        )

    async def report_ready(self) -> ReportNotice | None:
        return self.report

    async def mark_announced(self, month: str) -> None:
        self.announced.append(month)
        if self.report is not None and self.report.month == month:
            self.report = None


@dataclass
class NudgeWorld:
    w: EngineWorld
    sink: RecordingSink = field(init=False)
    care: StubCareAdvisor = field(default_factory=StubCareAdvisor)
    ids: Mapping[str, int] = field(default_factory=dict)
    anna: Actor = field(default=SYSTEM)

    def __post_init__(self) -> None:
        self.sink = RecordingSink(self)

    @property
    def store(self) -> NudgeStore:
        return self.w.container.get(NudgeStore)

    @property
    def clock(self) -> ManualClock:
        return self.w.clock

    def local(self, day: date, hour: int, minute: int = 0) -> datetime:
        return local_to_utc(day, time(hour, minute), BERLIN)

    def at(self, hour: int, minute: int = 0, *, day: date | None = None) -> None:
        """Set the clock to a household-local time (today unless a day is given)."""
        self.clock.set(self.local(day or self.w.today, hour, minute))

    async def settle(self) -> None:
        """Run what is due and deliver the events it wrote, until nothing more happens."""
        runner = self.w.container.get(JobRunner)
        for n in range(6):
            before = await self._outbox_size()
            await runner.run_due(self.clock.now())
            await self.w.drain()
            if n >= 1 and await self._outbox_size() == before:
                return  # a quiet pass after the first two: nothing more is going to happen

    async def _outbox_size(self) -> int:
        async with self.w.db.session() as session:
            return (await session.execute(select(func.max(OutboxRow.id)))).scalar_one() or 0

    async def set_clock_time(self, hour: int, minute: int = 0, *, day: date | None = None) -> None:
        self.at(hour, minute, day=day)
        await self.settle()

    async def nudges(self, kind: NudgeKind, day: date | None = None) -> tuple[Nudge, ...]:
        return await self.store.nudges_on(day or self.w.today, kind)

    async def care_message(self, day: date | None = None) -> Nudge | None:
        found = await self.nudges(NudgeKind.care_message, day)
        return found[0] if found else None

    async def delivered(self, kind: NudgeKind, member: MemberId | None = None) -> list[Nudge]:
        return [
            n
            for n, d in self.sink.handed
            if n.kind is kind and (member is None or d.member_id == member)
        ]

    async def evaluate(self) -> None:
        """Run the morning evaluation job now and deliver the events it wrote."""
        await self.w.container.get(JobRunner).run_now("engine.evaluate", self.clock.now())
        await self.w.drain()

    async def set_setting_row(self, **values: Any) -> None:
        """Write household settings directly (the service refuses some values)."""
        async with self.w.db.transaction() as session:
            await session.execute(update(HouseholdRow).values(**values))

    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind = TaskKind.water,
        *,
        due: date | None = None,
        earliest: date | None = None,
        latest: date | None = None,
        origin: TaskOrigin = TaskOrigin.ready_reading,  # reconcile leaves it alone
    ) -> OccurrenceId:
        today = self.w.today
        self.w._n += 1
        occ = await self.w.tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=plant_id,
                kind=kind,
                origin=origin,
                due_on=due or today,
                earliest_on=earliest or (due or today),
                latest_on=latest or (due or today),
                idempotency_key=f"nudge-test:{self.w._n}",
            ),
        )
        return occ.id

    async def switches(self, member: MemberId, *, care: bool, urgent: bool) -> None:
        users = self.w.container.get(Users)
        who = await users.member(member)
        await users.set_switches(
            member_actor(who.id, who.role), who.id, care_messages=care, urgent_alerts=urgent
        )
        await self.w.drain()

    def quiet_decisions(self) -> None:
        """Every plant's decision is "skip": evaluation makes no watering or check of its own, so a
        test controls which occurrences exist."""
        self.w.advisor.reply = lambda s: proposal(
            s, action=DecisionAction.skip, due_in_days=30, review_in_days=14
        )

    async def day_at(self, day: date, hour: int, minute: int = 0) -> None:
        await self.set_clock_time(hour, minute, day=day)

    async def members(self) -> tuple[MemberId, MemberId]:
        admin = self.w.admin.member_id
        helper = self.w.helper.member_id
        assert admin is not None and helper is not None
        return admin, helper


async def build_nudge_world(
    tmp_path: Path,
    template_db: Path,
    clock: ManualClock,
    *,
    canonical: bool = False,
    with_sink: bool = True,
) -> NudgeWorld:
    data = tmp_path / "data"
    data.mkdir()
    settings = make_settings(data)
    shutil.copy(template_db, settings.db_path)
    from plantnurse.container import Database

    db = Database(settings)
    container = build_container(settings, clock, db)
    book = ProfileBook()
    advisor = ScriptedAdvisor()
    advisor.clock = clock
    care = StubCareAdvisor()
    container.provide(SpeciesKnowledge, cast(Any, book))
    container.provide(DecisionAdvisor, cast(Any, advisor))
    container.provide(CareAdvisor, cast(Any, care))
    with container.registering():
        register_services(container)
        register_engine(container)
    for hook in container.startup_hooks:
        await hook()
    users = container.get(Users)
    admin = member_actor((await users.admin()).id, Role.admin)
    ids: Mapping[str, int] = {}
    if canonical:
        from plantnurse.domain.services import (
            Care,
            Health,
            Household,
            MessageMap,
            Notes,
            Photos,
            ServicesBundle,
        )

        bundle = ServicesBundle(
            users=users,
            household=container.get(Household),
            inventory=container.get(Inventory),
            care=container.get(Care),
            health=container.get(Health),
            notes=container.get(Notes),
            tasks=container.get(Tasks),
            photos=container.get(Photos),
            message_map=container.get(MessageMap),
        )
        ids = await load_household(bundle, admin, species=book)
        anna_id = MemberId(ids["anna"])
    else:
        invite = await users.create_invite(admin)
        anna_id = (await users.redeem_invite(invite.code, 100002, "Anna")).id
    from plantnurse.domain.services import Care, Health

    engine = cast(EngineImpl, container.get(Engine))
    world = EngineWorld(
        settings=settings,
        clock=clock,
        db=db,
        container=container,
        engine=engine,
        store=engine.store,
        jobs=EvaluationJobs(container, engine),
        book=book,
        advisor=advisor,
        admin=admin,
        helper=member_actor(anna_id, Role.helper),
        inventory=container.get(Inventory),
        care=container.get(Care),
        health=container.get(Health),
        tasks=container.get(Tasks),
    )
    nudge_world = NudgeWorld(w=world, ids=ids, care=care)
    if with_sink:
        container.provide(NudgeSink, cast(NudgeSink, nudge_world.sink))
    nudge_world.anna = world.helper
    return nudge_world


@pytest.fixture
async def nudge_world(
    tmp_path: Path, template_db: Path, manual_clock: ManualClock
) -> AsyncIterator[NudgeWorld]:
    world = await build_nudge_world(tmp_path, template_db, manual_clock)
    yield world
    await world.w.db.close()


@pytest.fixture
async def sinkless_world(
    tmp_path: Path, template_db: Path, manual_clock: ManualClock
) -> AsyncIterator[NudgeWorld]:
    """No nudge sink registered: the bot has not been built yet."""
    world = await build_nudge_world(tmp_path, template_db, manual_clock, with_sink=False)
    yield world
    await world.w.db.close()


@pytest.fixture
async def canonical_world(
    tmp_path: Path, template_db: Path, manual_clock: ManualClock
) -> AsyncIterator[NudgeWorld]:
    world = await build_nudge_world(tmp_path, template_db, manual_clock, canonical=True)
    yield world
    await world.w.db.close()


__all__ = [
    "BERLIN",
    "DeliveryFailed",
    "DeliveryReason",
    "NudgeWorld",
    "RecordingSink",
    "UrgentAlertContent",
    "build_nudge_world",
    "timedelta",
]
