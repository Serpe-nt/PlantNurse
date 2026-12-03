"""The conformance suites of tests/contracts/services.py against the real Care, Health, Notes,
Tasks and Inventory, wired through `services.register` (T10's file overrides two Inventory tests
because Care and Tasks did not exist there; here the whole suite runs, unchanged)."""

from __future__ import annotations

import pytest

from plantnurse.domain.services import Care, Health, Inventory, Notes, Tasks
from tests.contracts.services import (
    CareConformance,
    HealthConformance,
    InventoryConformance,
    NotesConformance,
    TasksConformance,
)
from tests.contracts.subject import Subject
from tests.services.care_tasks.conftest import CareWorld


class TestCare(CareConformance):
    @pytest.fixture
    def subject(self, care_world: CareWorld) -> Subject[Care]:
        return Subject(impl=care_world.bundle.care, clock=care_world.clock, arrange=care_world)


class TestHealth(HealthConformance):
    @pytest.fixture
    def subject(self, care_world: CareWorld) -> Subject[Health]:
        return Subject(impl=care_world.bundle.health, clock=care_world.clock, arrange=care_world)


class TestNotes(NotesConformance):
    @pytest.fixture
    def subject(self, care_world: CareWorld) -> Subject[Notes]:
        return Subject(impl=care_world.bundle.notes, clock=care_world.clock, arrange=care_world)


class TestTasks(TasksConformance):
    @pytest.fixture
    def subject(self, care_world: CareWorld) -> Subject[Tasks]:
        return Subject(impl=care_world.bundle.tasks, clock=care_world.clock, arrange=care_world)


class TestInventory(InventoryConformance):
    """The full suite, no overrides: archive cancels through the real Tasks, the revision test
    runs through the real Care and Tasks."""

    @pytest.fixture
    def subject(self, care_world: CareWorld) -> Subject[Inventory]:
        return Subject(impl=care_world.bundle.inventory, clock=care_world.clock, arrange=care_world)
