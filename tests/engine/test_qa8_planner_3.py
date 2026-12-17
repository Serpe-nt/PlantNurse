"""QA8 planner batch 3: a water culture plant keeps no check it cannot answer, and an archive and restore
gives its water change back (care-rules.md 1 rule 1 and 12, services.md Inventory 7)."""

from __future__ import annotations

from plantnurse.domain.enums import GrowingMedium, TaskKind, TaskOrigin
from plantnurse.domain.services import PlantFactsUpdate
from tests.engine.care_windows.conftest import occurrences_of, planner_of
from tests.engine.conftest import EngineWorld

CHECKS = (TaskKind.check, TaskKind.reservoir_check)


async def test_no_check_is_open_after_a_switch_to_water_culture_and_the_daily_pass(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant()
    await w.drain()
    assert await occurrences_of(w, pid, *CHECKS)
    await w.inventory.update_facts(
        w.admin, pid, PlantFactsUpdate(medium=GrowingMedium.water_culture)
    )
    await w.drain()
    await planner_of(w).reconcile_occurrences(w.today)
    await w.drain()
    assert await occurrences_of(w, pid, *CHECKS) == []


async def test_a_water_culture_plant_has_its_water_change_again_after_restore(
    engine_world: EngineWorld,
) -> None:
    w = engine_world
    pid = await w.new_plant(medium=GrowingMedium.water_culture)
    await w.drain()
    await planner_of(w).plant_pass(pid)
    await w.drain()
    before = await occurrences_of(w, pid, TaskKind.water_change)
    assert before
    await w.inventory.archive(w.admin, pid)
    await w.drain()
    assert await w.tasks.open_for_plant(pid) == ()
    await w.inventory.restore(w.admin, pid)
    await w.drain()
    await planner_of(w).plant_pass(pid)
    await w.drain()
    after = await occurrences_of(w, pid, TaskKind.water_change)
    assert len(after) == 1 and after[0].origin is TaskOrigin.recurrence
