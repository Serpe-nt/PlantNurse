"""The core fakes against their conformance suites (T03), and one typed assignment per fake.

The assignments below are what mypy checks: each fake is accepted where its protocol is expected.
"""

from __future__ import annotations

import pytest

from plantnurse.container import JobRunner
from plantnurse.domain.actor import member_actor
from plantnurse.domain.care_advisor import CareAdvisor, ReportNotice
from plantnurse.domain.engine import CareGuard, DecisionStore, Engine
from plantnurse.domain.enums import GrowingMedium, Language
from plantnurse.domain.ids import MemberId
from plantnurse.domain.nudges import AdminNotices, NudgeSink, NudgeStore, UrgentAlerts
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
from tests.contracts.care_advisor import CareAdvisorConformance
from tests.contracts.engine import (
    CareGuardConformance,
    DecisionStoreConformance,
    EngineGuardsConformance,
    EngineWindowsConformance,
    JobRunnerConformance,
)
from tests.contracts.nudges import (
    AdminNoticesConformance,
    NudgeSinkConformance,
    NudgeStoreConformance,
    UrgentAlertsConformance,
)
from tests.contracts.services import (
    CareConformance,
    HealthConformance,
    HouseholdConformance,
    InventoryConformance,
    MessageMapConformance,
    NotesConformance,
    PhotosConformance,
    TasksConformance,
    UsersConformance,
)
from tests.contracts.subject import Subject
from tests.fakes.engine import FakeCareGuard, FakeDecisionStore, FakeEngine, FakeJobRunner
from tests.fakes.household import HouseholdIds
from tests.fakes.lang import mark
from tests.fakes.nudges import (
    FakeAdminNotices,
    FakeNudgeArrange,
    FakeNudgeSink,
    FakeNudgeStore,
    FakeUrgentAlerts,
)
from tests.fakes.plugin_core import FakeWorld
from tests.fakes.services import FakeServicesArrange


def assert_typed(world: FakeWorld) -> None:
    """Never called: one typed assignment per fake, so mypy proves each satisfies its protocol."""
    _engine: Engine = FakeEngine(world.services.store)
    _guard: CareGuard = FakeCareGuard(world.services.store)
    _decisions: DecisionStore = FakeDecisionStore(world.services.store)
    _jobs: JobRunner = FakeJobRunner(world.services.store)
    store = world.services.store
    nudges = FakeNudgeStore(store)
    _store: NudgeStore = nudges
    _urgent: UrgentAlerts = FakeUrgentAlerts(store, nudges)
    _notices: AdminNotices = FakeAdminNotices(store, nudges)
    _sink: NudgeSink = FakeNudgeSink(store)
    _advisor: CareAdvisor = world.advisor


class TestFakeEngineGuards(EngineGuardsConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[Engine]:
        w = fake_services
        return Subject(impl=w.engine, clock=w.clock, arrange=w.engine_arrange)


class TestFakeEngineWindows(EngineWindowsConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[Engine]:
        w = fake_services
        return Subject(impl=w.engine, clock=w.clock, arrange=w.engine_arrange)


class TestFakeCareGuard(CareGuardConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[CareGuard]:
        w = fake_services
        return Subject(impl=w.engine, clock=w.clock, arrange=w.engine_arrange)


class TestFakeDecisionStore(DecisionStoreConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[DecisionStore]:
        w = fake_services
        return Subject(impl=w.engine.decisions, clock=w.clock, arrange=w.decisions_arrange)


class TestFakeJobRunner(JobRunnerConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[JobRunner]:
        w = fake_services
        return Subject(impl=w.jobs, clock=w.clock, arrange=w.jobs_arrange)


def nudge_arrange(world: FakeWorld, ids: HouseholdIds) -> FakeNudgeArrange:
    return FakeNudgeArrange(world.services, world.nudges, world.sink, ids)


class TestFakeNudgeStore(NudgeStoreConformance):
    @pytest.fixture
    def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[NudgeStore]:
        w = fake_services
        return Subject(impl=w.nudges, clock=w.clock, arrange=nudge_arrange(w, canonical_household))


class TestFakeUrgentAlerts(UrgentAlertsConformance):
    @pytest.fixture
    def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[UrgentAlerts]:
        w = fake_services
        return Subject(impl=w.urgent, clock=w.clock, arrange=nudge_arrange(w, canonical_household))


class TestFakeAdminNotices(AdminNoticesConformance):
    @pytest.fixture
    def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[AdminNotices]:
        w = fake_services
        return Subject(impl=w.notices, clock=w.clock, arrange=nudge_arrange(w, canonical_household))


class TestFakeNudgeSink(NudgeSinkConformance):
    @pytest.fixture
    def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[NudgeSink]:
        w = fake_services
        return Subject(impl=w.sink, clock=w.clock, arrange=nudge_arrange(w, canonical_household))


async def services_arrange(world: FakeWorld, ids: HouseholdIds) -> FakeServicesArrange:
    members = {m.id: m for m in await world.services.users.members()}
    admin = member_actor(MemberId(ids["alex"]), members[MemberId(ids["alex"])].role)
    helper = member_actor(MemberId(ids["anna"]), members[MemberId(ids["anna"])].role)
    return FakeServicesArrange(world.services, ids, admin, helper)


class TestFakeUsers(UsersConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Users]:
        w = fake_services
        return Subject(
            impl=w.services.users,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeHousehold(HouseholdConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Household]:
        w = fake_services
        return Subject(
            impl=w.services.household,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeInventory(InventoryConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Inventory]:
        w = fake_services
        return Subject(
            impl=w.services.inventory,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakePhotos(PhotosConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Photos]:
        w = fake_services
        return Subject(
            impl=w.services.photos,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeMessageMap(MessageMapConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[MessageMap]:
        w = fake_services
        return Subject(
            impl=w.services.message_map,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeCare(CareConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Care]:
        w = fake_services
        return Subject(
            impl=w.services.care,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeHealth(HealthConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Health]:
        w = fake_services
        return Subject(
            impl=w.services.health,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeNotes(NotesConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Notes]:
        w = fake_services
        return Subject(
            impl=w.services.notes,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeTasks(TasksConformance):
    @pytest.fixture
    async def subject(
        self, fake_services: FakeWorld, canonical_household: HouseholdIds
    ) -> Subject[Tasks]:
        w = fake_services
        return Subject(
            impl=w.services.tasks,
            clock=w.clock,
            arrange=await services_arrange(w, canonical_household),
        )


class TestFakeCareAdvisor(CareAdvisorConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[CareAdvisor]:
        w = fake_services
        return Subject(impl=w.advisor, clock=w.clock, arrange=w.advisor_arrange)


def test_fakes_mark_display_texts_for_a_non_english_reader(fake_services: FakeWorld) -> None:
    """tests/fakes/lang.py: English unchanged; any other language marked, so a test sees it was passed."""
    advisor = fake_services.advisor
    en = advisor.check_wording_for(GrowingMedium.soil, None)
    uk = advisor.check_wording_for(GrowingMedium.soil, None, lang=Language.uk)
    assert en is not None and uk is not None
    assert uk.question == f"[uk] {en.question}"
    assert [a.label for a in uk.answers] == [f"[uk] {a.label}" for a in en.answers]
    assert uk.check_kind is en.check_kind and uk.key == en.key
    notice = ReportNotice(month="2026-11", line="Ready.")
    assert mark(Language.en, notice) is notice and mark(Language.uk, notice).line == "[uk] Ready."
