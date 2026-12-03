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
    def subject(self, engine_world: EngineWorld) -> Subject[Engine]:
        return Subject(
            impl=engine_world.engine, clock=engine_world.clock, arrange=Arrange(engine_world)
        )


class TestCareGuard(CareGuardConformance):
    @pytest.fixture
    def subject(self, engine_world: EngineWorld) -> Subject[CareGuard]:
        guard = engine_world.container.get(CareGuard)
        return Subject(impl=guard, clock=engine_world.clock, arrange=Arrange(engine_world))


class TestDecisionStore(DecisionStoreConformance):
    @pytest.fixture
    def subject(self, engine_world: EngineWorld) -> Subject[DecisionStore]:
        store = engine_world.container.get(DecisionStore)
        return Subject(impl=store, clock=engine_world.clock, arrange=Arrange(engine_world))


class TestJobRunner(JobRunnerConformance):
    """A runner of its own on an empty registry (the container's holds the packages' jobs)."""

    @pytest.fixture
    def subject(self, engine_world: EngineWorld) -> Subject[JobRunner]:
        registry = JobRegistry()
        engine = engine_world.engine
        household = engine_world.container.get(Household)

        async def settings() -> object:
            return await household.settings()

        runner = JobRunnerImpl(
            db=engine_world.db,
            clock=engine_world.clock,
            registry=registry,
            zone=engine.deps.zone,
            settings=settings,  # type: ignore[arg-type]
        )
        return Subject(
            impl=runner, clock=engine_world.clock, arrange=JobArrange(engine_world, registry)
        )
