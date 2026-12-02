"""The canonical household: shape, refusal of a second load, seed_cycles, determinism."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.clock import ManualClock
from plantnurse.domain.enums import GrowingMedium, PlantStatus, Role
from plantnurse.domain.errors import Refused
from plantnurse.domain.ids import PlantId
from tests.fakes.household import CANONICAL_HOUSEHOLD, HouseholdIds, load_household, seed_cycles
from tests.fakes.plugin_core import FakeWorld, build_world


async def test_load_household_creates_the_canonical_data(
    fake_services: FakeWorld, canonical_household: HouseholdIds
) -> None:
    sv = fake_services.services
    members = await sv.users.members()
    rooms = await sv.inventory.rooms()
    plants = await sv.inventory.plants()
    assert [(m.display_name, m.role, m.telegram_user_id) for m in members] == [
        ("Alex", Role.admin, 100001),
        ("Anna", Role.helper, 100002),
    ]
    assert len(rooms) == 3
    assert sum(len(r.windows) for r in rooms) == 3
    assert len(plants) == 12
    assert {p.key for p in CANONICAL_HOUSEHOLD.plants} <= set(canonical_household)
    assert (await sv.household.location()) is not None
    assert await sv.household.time_zone() == "Europe/Berlin"


async def test_second_load_is_refused_and_adds_nothing(
    fake_services: FakeWorld, canonical_household: HouseholdIds
) -> None:
    sv = fake_services.services
    with pytest.raises(Refused):
        await load_household(sv.bundle, await fake_services.admin())
    assert len(await sv.inventory.plants()) == 12
    assert len(await sv.users.members()) == 2


async def test_data_covers_every_medium_status_and_outdoor_case(
    fake_services: FakeWorld, canonical_household: HouseholdIds
) -> None:
    plants = await fake_services.services.inventory.plants()
    assert {p.medium for p in plants} == set(GrowingMedium)
    assert {p.status for p in plants} == set(PlantStatus)
    outdoor = [p for p in plants if p.outdoor]
    assert any(p.rain_exposed for p in outdoor)
    assert any(not p.rain_exposed for p in outdoor)
    assert canonical_household["unknown_plant"] in {p.id for p in plants if p.species_key is None}


async def test_seed_cycles_puts_the_monstera_past_calibration(
    fake_services: FakeWorld, canonical_household: HouseholdIds, manual_clock: ManualClock
) -> None:
    sv = fake_services.services
    monstera = PlantId(canonical_household["monstera"])
    before = fake_services.engine
    state = await before.evaluation_state(monstera)
    assert state.calibrating
    end = manual_clock.now() - timedelta(days=1)
    await seed_cycles(sv.bundle, "monstera", 3, 7, end, clock=manual_clock)
    state = await before.evaluation_state(monstera)
    assert not state.calibrating
    assert manual_clock.now() == end + timedelta(days=1)  # the clock is put back
    cycle = await sv.care.care_cycle(monstera)
    assert cycle.started_by is not None
    assert cycle.started_by.happened_at == end
    assert len(await sv.care.cycles(monstera, limit=10)) >= 3


async def test_two_worlds_hold_identical_data(manual_clock: ManualClock) -> None:
    dumps = []
    for _ in range(2):
        world = build_world(ManualClock(manual_clock.now()))
        ids = await load_household(
            world.services.bundle, await world.admin(), species=world.profiles
        )
        plants = await world.services.inventory.plants()
        dumps.append(
            (
                dict(ids),
                [p.model_dump(mode="json") for p in plants],
                world.services.store.events,
            )
        )
    assert dumps[0][0] == dumps[1][0]
    assert dumps[0][1] == dumps[1][1]
    assert [e.model_dump(mode="json") for e in dumps[0][2]] == [
        e.model_dump(mode="json") for e in dumps[1][2]
    ]
