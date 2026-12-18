"""QA round 9, batch P03 (care): genus profiles reach species plants; a closed episode's plan is not the card."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.care.handlers import Handlers
from plantnurse.domain import events as ev
from plantnurse.domain.enums import PlantStatus
from plantnurse.domain.ids import PlantId, SpeciesKey
from tests.care.conftest import CareWorld, template_db, world  # noqa: F401  (pytest fixtures)
from tests.care.test_recovery import jobs, stages


async def test_a_genus_profile_reevaluates_the_species_plants_of_that_genus(
    world: CareWorld,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    w = world
    pid = await w.plant()  # species key "arranged species N": the genus is "arranged"
    other = await w.plant()
    seen: list[PlantId] = []

    async def record(plant_id: PlantId, *_a: Any, **_k: Any) -> None:
        seen.append(plant_id)

    monkeypatch.setattr(w.advisor, "evaluate_risks", record)
    plant = await w.inventory.plant(pid)
    assert plant.species_key is not None and " " in plant.species_key
    genus = SpeciesKey(plant.species_key.split(" ")[0])
    event = ev.SpeciesProfileChangedEvent(
        species_key=genus, version=2, reason="regenerated", occurred_at=w.clock.now()
    )
    await Handlers(w.advisor).on_profile(event)
    assert set(seen) == {pid, other}
    seen.clear()
    exact = ev.SpeciesProfileChangedEvent(
        species_key=SpeciesKey("somewhere else"),
        version=2,
        reason="regenerated",
        occurred_at=w.clock.now(),
    )
    await Handlers(w.advisor).on_profile(exact)
    assert seen == []


async def test_a_closed_episodes_rescue_plan_is_not_the_plan_of_the_next_episode(
    world: CareWorld,  # noqa: F811
) -> None:
    w = world
    w.ai.rescue_script = stages(0, 3, 7)
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    first = await w.advisor.current_plan(pid)
    assert first is not None and first.health_log_id is not None
    w.advance(hours=1)
    await w.set_status(pid, PlantStatus.stressed)
    await w.set_status(pid, PlantStatus.healthy)
    await w.drain()
    assert await w.advisor.recovery_episode(pid) is None
    w.advance(days=10)
    await w.set_status(pid, PlantStatus.stressed)
    await jobs(w)
    assert await w.advisor.recovery_episode(pid) is not None
    assert await w.advisor.current_plan(pid) is None
