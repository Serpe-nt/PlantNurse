"""Care, Health, Notes and Tasks: the second half of the services (T14).

`plantnurse.services.register` finds this sub-package and calls `register` after it has provided
Users, Household, Inventory, Photos and the lifecycle hooks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from plantnurse.domain.engine import CareGuard, Engine
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Care, Health, Household, Inventory, Notes, Photos, Tasks
from plantnurse.services.care_tasks.care import CareService
from plantnurse.services.care_tasks.deps import Deps
from plantnurse.services.care_tasks.health import HealthService
from plantnurse.services.care_tasks.intake import IntakeQuestions
from plantnurse.services.care_tasks.lifecycle import (
    on_member_removed,
    on_plant_archived,
    on_plant_purged,
)
from plantnurse.services.care_tasks.notes import NotesService
from plantnurse.services.care_tasks.observations import PACKAGE, forget_plant
from plantnurse.services.care_tasks.tasks import TasksService
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.uow import Tx, UnitOfWork

if TYPE_CHECKING:
    from plantnurse.container import Container


def register(container: Container) -> None:
    """Provide Care, Health, Notes and Tasks and plug the hooks into T10's registry."""
    deps = Deps(
        uow=UnitOfWork(container.db, container.clock),
        household=container.get(Household),
        guard=lambda: container.get(CareGuard),  # the engine registers later: look up per call
        engine=lambda: container.get(Engine),
        state=container.state_for(PACKAGE),
    )
    intake = IntakeQuestions()
    container.provide(Care, CareService(deps, intake))
    container.provide(Health, HealthService(deps, container.get(Inventory), container.get(Photos)))
    container.provide(Notes, NotesService(deps))
    container.provide(Tasks, TasksService(deps, container.get(Photos)))
    hooks = container.get(LifecycleHooks)
    hooks.set_intake(intake)
    hooks.on_plant_archived(on_plant_archived)

    async def purged(tx: Tx, plant_id: PlantId) -> None:
        await forget_plant(deps.state, tx.session, plant_id)  # before the occurrence rows go
        await on_plant_purged(tx, plant_id)

    hooks.on_plant_purged(purged)
    hooks.on_member_removed(on_member_removed)
