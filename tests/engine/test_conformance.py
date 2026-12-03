"""The conformance suites of tests/contracts/engine.py against the real engine, on real services."""

from __future__ import annotations

import pytest

from plantnurse.container import JobRegistry, JobRunner
from plantnurse.domain.engine import CareGuard, DecisionStore, Engine
from plantnurse.domain.services import Household
from plantnurse.engine.job_runner.runner import JobRunnerImpl
from tests.contracts.engine import (
    CareGuardConformance,
    DecisionStoreConformance,
    EngineGuardsConformance,
    JobRunnerConformance,
)
from tests.contracts.subject import Subject
from tests.engine.conftest import Arrange, EngineWorld, JobArrange


class TestEngineGuards(EngineGuardsConformance):
    @pytest.fixture
    def subject(self, bare_world: EngineWorld) -> Subject[Engine]:
        return Subject(impl=bare_world.engine, clock=bare_world.clock, arrange=Arrange(bare_world))


class TestCareGuard(CareGuardConformance):
    @pytest.fixture
    def subject(self, bare_world: EngineWorld) -> Subject[CareGuard]:
        guard = bare_world.container.get(CareGuard)
        return Subject(impl=guard, clock=bare_world.clock, arrange=Arrange(bare_world))


class TestDecisionStore(DecisionStoreConformance):
    @pytest.fixture
    def subject(self, bare_world: EngineWorld) -> Subject[DecisionStore]:
        store = bare_world.container.get(DecisionStore)
        return Subject(impl=store, clock=bare_world.clock, arrange=Arrange(bare_world))


class TestJobRunner(JobRunnerConformance):
    """A runner of its own on an empty registry (the container's holds the packages' jobs)."""

    @pytest.fixture
    def subject(self, bare_world: EngineWorld) -> Subject[JobRunner]:
        registry = JobRegistry()
        engine = bare_world.engine
        household = bare_world.container.get(Household)

        async def settings() -> object:
            return await household.settings()

        runner = JobRunnerImpl(
            db=bare_world.db,
            clock=bare_world.clock,
            registry=registry,
            zone=engine.deps.zone,
            settings=settings,  # type: ignore[arg-type]
        )
        return Subject(
            impl=runner, clock=bare_world.clock, arrange=JobArrange(bare_world, registry)
        )
