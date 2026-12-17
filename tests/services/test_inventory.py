"""Inventory: plants, facts, placements, revisions (services.md Inventory)."""

from __future__ import annotations

from datetime import timedelta
from typing import cast

import pytest

from plantnurse.domain.enums import (
    FactState,
    GrowingMedium,
    HeightPreset,
    HeightSource,
    LazyFact,
    PlantStatus,
    PotMaterial,
    PotSize,
    SpotDistance,
    SpotSide,
    Wall,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import MemberId, PlantId, RoomId, SpeciesKey, WindowId
from plantnurse.domain.services import NewPlant, PlacementInput, PlantFactsUpdate
from plantnurse.services.common.plants import bump_care_state_revision, set_plant_status
from tests.fakes.factories import room as room_geometry
from tests.fakes.factories import window as window_geometry
from tests.services.conftest import World
from tests.services.helpers import geometry_of, second_helper, study

MIN = timedelta(minutes=1)
HOUR = timedelta(hours=1)


async def test_a_plant_needs_only_a_name_and_a_room(world: World) -> None:
    room = await study(world)
    plant = await world.inventory.create_plant(
        world.helper, NewPlant(room_id=room.id, nickname="Pilea")
    )
    assert plant.species_key is None and plant.species_name is None
    assert plant.medium is GrowingMedium.unknown and plant.pot_size is PotSize.unknown
    assert plant.pot_material is PotMaterial.unknown and plant.saucer is None
    assert plant.status is PlantStatus.healthy and plant.archived_at is None
    assert (plant.revision, plant.care_state_revision) == (1, 0)
    assert plant.added_by == world.helper.member_id and plant.added_at == world.clock.now()
    placement = plant.placement
    assert placement is not None and placement.room_id == room.id
    assert placement.x_m is None and placement.y_m is None  # the room is known, the spot is not
    assert (placement.canopy_height_m, placement.height_source) == (0.8, HeightSource.default)
    assert await world.inventory.fact_states(plant.id) == {}
    assert await world.inventory.next_missing_fact(plant.id) is LazyFact.spot
    (event,) = (await world.events("plant_created"))[-1:]
    assert (event.plant_id, event.added_by) == (plant.id, world.helper.member_id)


async def test_facts_the_plant_is_created_with_count_as_answered(world: World) -> None:
    room = await study(world)
    plant = await world.inventory.create_plant(
        world.admin,
        NewPlant(
            room_id=room.id, nickname="Sage", medium=GrowingMedium.soil, pot_size=PotSize.small
        ),
    )
    assert await world.inventory.fact_states(plant.id) == {
        LazyFact.pot: FactState.answered,
        LazyFact.medium: FactState.answered,
    }
    assert await world.inventory.next_missing_fact(plant.id) is LazyFact.spot


async def test_default_nicknames(world: World) -> None:
    room = await study(world)
    named = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room.id, species_name="Monstera deliciosa")
    )
    assert named.nickname == "Monstera deliciosa"
    first = await world.inventory.create_plant(world.admin, NewPlant(room_id=room.id))
    second = await world.inventory.create_plant(world.admin, NewPlant(room_id=room.id))
    # the canonical household already uses "Plant 9": the next free number follows it
    assert (first.nickname, second.nickname) == ("Plant 10", "Plant 11")
    with pytest.raises(ValidationFailed) as long_:
        await world.inventory.create_plant(
            world.admin, NewPlant(room_id=room.id, nickname="x" * 41)
        )
    assert (long_.value.field, long_.value.reason) == ("nickname", "too_long")
    with pytest.raises(NotFound):
        await world.inventory.create_plant(world.admin, NewPlant(room_id=RoomId(9999)))


async def test_same_as_the_last_plant_is_per_member(world: World) -> None:
    helper_id = cast(MemberId, world.helper.member_id)
    admin_id = cast(MemberId, world.admin.member_id)
    study_room = await study(world)
    assert await world.inventory.last_plant_defaults(helper_id) is None
    mine = NewPlant(
        room_id=study_room.id,
        nickname="Mine",
        medium=GrowingMedium.bark,
        pot_size=PotSize.small,
        pot_material=PotMaterial.terracotta,
    )
    await world.inventory.create_plant(world.helper, mine)
    world.clock.advance(MIN)
    await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room_of(world, "bedroom"), nickname="Theirs")
    )
    defaults = await world.inventory.last_plant_defaults(helper_id)
    assert defaults is not None
    assert (defaults.room_id, defaults.medium, defaults.pot_size) == (
        study_room.id,
        GrowingMedium.bark,
        PotSize.small,
    )
    assert defaults.pot_material is PotMaterial.terracotta
    other = await world.inventory.last_plant_defaults(admin_id)
    assert other is not None and other.room_id == room_of(world, "bedroom")


def room_of(world: World, key: str) -> RoomId:
    return RoomId(world.ids[key])


async def test_a_helper_edits_their_plant_for_24_hours_and_nobody_elses(world: World) -> None:
    room = await study(world)
    mine = await world.inventory.create_plant(
        world.helper, NewPlant(room_id=room.id, nickname="Pilea", pot_size=PotSize.medium)
    )
    other = await second_helper(world)
    update = PlantFactsUpdate(pot_diameter_cm=14)
    world.clock.advance(timedelta(hours=23, minutes=59))
    assert (await world.inventory.update_facts(world.helper, mine.id, update)).pot_diameter_cm == 14
    with pytest.raises(PermissionDenied):
        await world.inventory.update_facts(other, mine.id, PlantFactsUpdate(pot_diameter_cm=18))
    assert not await world.inventory.can_edit_facts(other, mine.id)
    world.clock.advance(2 * MIN)  # 24 h 01 min after adding
    with pytest.raises(PermissionDenied):
        await world.inventory.update_facts(
            world.helper, mine.id, PlantFactsUpdate(pot_diameter_cm=18)
        )
    # a pot change from 14 cm to 18 cm: one call by the admin
    changed = await world.inventory.update_facts(
        world.admin, mine.id, PlantFactsUpdate(pot_diameter_cm=18)
    )
    assert changed.pot_diameter_cm == 18
    with pytest.raises(PermissionDenied):  # and never another member's plant
        await world.inventory.update_facts(
            world.helper, PlantId(world.ids["monstera"]), PlantFactsUpdate(nickname="Mine now")
        )
    (event,) = (await world.events("plant_facts_changed"))[-1:]
    assert event.fields == ("pot_diameter_cm",) and event.resolved_occurrence_ids == ()


async def test_a_pot_change_by_the_adder_within_a_day(world: World) -> None:
    room = await study(world)
    mine = await world.inventory.create_plant(
        world.helper,
        NewPlant(room_id=room.id, nickname="Pilea"),
    )
    other = await second_helper(world)
    await world.inventory.update_facts(world.helper, mine.id, PlantFactsUpdate(pot_diameter_cm=14))
    after = await world.inventory.update_facts(
        world.helper, mine.id, PlantFactsUpdate(pot_diameter_cm=18)
    )
    assert after.pot_diameter_cm == 18
    assert (await world.inventory.fact_states(mine.id))[LazyFact.pot] is FactState.answered
    with pytest.raises(PermissionDenied):
        await world.inventory.update_facts(other, mine.id, PlantFactsUpdate(pot_diameter_cm=22))
    assert (await world.inventory.plant(mine.id)).pot_diameter_cm == 18


async def test_fact_updates_validate_and_a_repeat_writes_nothing(world: World) -> None:
    plant = PlantId(world.ids["monstera"])
    for bad, field_, reason in (
        (PlantFactsUpdate(nickname="  "), "nickname", "empty"),
        (PlantFactsUpdate(nickname="x" * 41), "nickname", "too_long"),
        (PlantFactsUpdate(pot_diameter_cm=0), "pot_diameter_cm", "out_of_range"),
        (PlantFactsUpdate(medium=None), "medium", "required"),
    ):
        with pytest.raises(ValidationFailed) as err:
            await world.inventory.update_facts(world.admin, plant, bad)
        assert (err.value.field, err.value.reason) == (field_, reason)
    await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(saucer=True))
    before = await world.outbox_count()
    await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(saucer=True))
    assert await world.outbox_count() == before
    cleared = await world.inventory.update_facts(
        world.admin, plant, PlantFactsUpdate(pot_diameter_cm=None, saucer=None)
    )
    assert cleared.pot_diameter_cm is None and cleared.saucer is None


async def test_a_typed_diameter_names_the_size_it_set_in_the_event(world: World) -> None:
    plant = PlantId(world.ids["monstera"])  # a medium pot
    await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(pot_diameter_cm=28))
    (event,) = (await world.events("plant_facts_changed"))[-1:]
    assert event.fields == ("pot_diameter_cm", "pot_size")
    assert (await world.inventory.plant(plant)).pot_size is PotSize.extra_large
    # a size given with the diameter is the person's own: only the diameter changes
    await world.inventory.update_facts(
        world.admin, plant, PlantFactsUpdate(pot_diameter_cm=11, pot_size=PotSize.extra_large)
    )
    (event,) = (await world.events("plant_facts_changed"))[-1:]
    assert event.fields == ("pot_diameter_cm",)
    # a diameter that maps to the size already stored changes only the diameter
    await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(pot_diameter_cm=29))
    (event,) = (await world.events("plant_facts_changed"))[-1:]
    assert event.fields == ("pot_diameter_cm",)


async def test_a_plant_created_with_a_pot_height_has_the_pot_fact_answered(world: World) -> None:
    room = await study(world)
    plant = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room.id, pot_height_cm=20)
    )
    assert (await world.inventory.fact_states(plant.id))[LazyFact.pot] is FactState.answered
    assert plant.pot_size is PotSize.unknown  # a height alone says nothing of the width


async def test_a_move_adds_a_placement_and_keeps_the_history(world: World) -> None:
    room = await study(world)
    plant = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room_of(world, "bedroom"), nickname="Walker")
    )
    start = world.clock.now()
    first = plant.placement
    assert first is not None
    world.clock.advance(2 * HOUR)
    moved = await world.inventory.place(
        world.admin,
        plant.id,
        PlacementInput(room_id=room.id, x_m=1.0, y_m=1.0, height_preset=HeightPreset.floor),
    )
    rows = await world.inventory.placements(plant.id)
    assert rows == (first, moved)  # earlier rows are never rewritten
    assert await world.inventory.placement_at(plant.id, start + HOUR) == first
    assert await world.inventory.placement_at(plant.id, start - HOUR) is None
    assert await world.inventory.placement_at(plant.id, world.clock.now()) == moved
    assert (await world.inventory.plant(plant.id)).revision == plant.revision + 1
    assert await world.inventory.placements(plant.id, since=start + HOUR) == (first, moved)
    assert await world.inventory.placements(plant.id, since=world.clock.now()) == (moved,)
    in_old_room = await world.inventory.room_placements(room_of(world, "bedroom"))
    assert first in in_old_room  # ended placements stay in the room's history
    assert first not in await world.inventory.room_placements(
        room_of(world, "bedroom"), since=world.clock.now()
    )
    newest_first = await world.inventory.room_placements(room.id)
    assert newest_first[0] == moved
    (event,) = (await world.events("placement_changed"))[-1:]
    assert (event.room_id, event.previous_room_id, event.outdoor) == (
        room.id,
        room_of(world, "bedroom"),
        False,
    )


async def test_placement_rules(world: World) -> None:
    room = await study(world)
    plant = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room.id, nickname="Walker")
    )

    def at(x: float | None, y: float | None, **kw: object) -> PlacementInput:
        return PlacementInput(
            room_id=room.id,
            x_m=x,
            y_m=y,
            height_preset=HeightPreset.floor,
            **kw,
        )

    for bad, field_, reason in (
        (at(9.0, 1.0), "x_m", "outside_floor"),
        (at(1.0, None), "y_m", "incomplete"),
        (at(1.0, 1.0, canopy_width_m=0), "canopy_width_m", "out_of_range"),
        (
            PlacementInput(room_id=room.id, x_m=1, y_m=1, height_preset=HeightPreset.exact),
            "canopy_height_m",
            "out_of_range",
        ),
        (at(1.0, 1.0, effective_from=world.clock.now() - HOUR), "effective_from", "before_current"),
        (at(1.0, 1.0, effective_from=world.clock.now() + HOUR), "effective_from", "future"),
    ):
        with pytest.raises(ValidationFailed) as err:
            await world.inventory.place(world.admin, plant.id, bad)
        assert (err.value.field, err.value.reason) == (field_, reason)
    kept = await world.inventory.place(world.admin, plant.id, at(1.0, 1.0, canopy_width_m=0.4))
    again = await world.inventory.place(world.admin, plant.id, at(2.0, 1.0))
    assert kept.canopy_width_m == 0.4 and again.canopy_width_m == 0.4  # the plant's own width


async def test_neighbours_are_found_by_distance_in_the_same_room(world: World) -> None:
    room = await study(world)
    ids: dict[str, PlantId] = {}
    for name, x in (("a", 1.0), ("b", 1.8), ("c", 2.2), ("far", 3.0)):
        plant = await world.inventory.create_plant(
            world.admin, NewPlant(room_id=room.id, nickname=name)
        )
        await world.inventory.place(
            world.admin,
            plant.id,
            PlacementInput(room_id=room.id, x_m=x, y_m=1.0, height_preset=HeightPreset.floor),
        )
        ids[name] = plant.id
    nowhere = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room.id, nickname="nowhere")
    )
    elsewhere = await world.inventory.create_plant(
        world.admin, NewPlant(room_id=room_of(world, "bedroom"), nickname="elsewhere")
    )
    await world.inventory.place(
        world.admin,
        elsewhere.id,
        PlacementInput(
            room_id=room_of(world, "bedroom"), x_m=1.0, y_m=1.0, height_preset=HeightPreset.floor
        ),
    )
    assert await world.inventory.neighbours(ids["a"], 1.0) == (ids["b"],)  # 1.2 m away is not
    assert await world.inventory.neighbours(ids["a"], 1.25) == (ids["b"], ids["c"])
    assert await world.inventory.neighbours(ids["a"], 2.0) == (ids["b"], ids["c"], ids["far"])
    assert await world.inventory.neighbours(nowhere.id, 10.0) == ()  # no known position
    await world.inventory.archive(world.admin, ids["b"])
    assert await world.inventory.neighbours(ids["a"], 1.0) == ()


async def test_a_spot_by_a_window_and_its_distance(world: World) -> None:
    aloe = PlantId(world.ids["aloe"])
    window = WindowId(world.ids["bedroom_north"])
    placement = await world.inventory.set_spot(
        world.admin, aloe, window, SpotDistance.under_1m, SpotSide.centre
    )
    assert placement.window_id == window and placement.spot_distance is SpotDistance.under_1m
    assert (placement.x_m, placement.y_m) == (1.75, 3.0)  # centre of the window, 0.5 m in
    (nearest,) = await world.inventory.nearest_windows(aloe)
    assert nearest.window_id == window and nearest.distance_m == pytest.approx(0.5)
    with pytest.raises(ValidationFailed) as err:
        await world.inventory.set_spot(
            world.admin, aloe, WindowId(9999), SpotDistance.sill, SpotSide.left
        )
    assert err.value.reason == "unknown_window"
    kept = await world.inventory.set_spot(
        world.admin, aloe, None, SpotDistance.over_3m, SpotSide.right
    )
    assert (kept.x_m, kept.y_m) == (1.75, 3.0) and kept.window_id is None  # distance only
    assert await world.inventory.nearest_windows(PlantId(world.ids["basil"])) == ()  # outdoor


async def test_height_presets_and_exact_values(world: World) -> None:
    aloe = PlantId(world.ids["aloe"])
    sill = await world.inventory.set_height(world.admin, aloe, HeightPreset.sill)
    assert sill.canopy_height_m == pytest.approx(1.1)  # the bedroom sill is 0.9 m, plus 0.2
    assert sill.height_source is HeightSource.preset
    exact = await world.inventory.set_height(
        world.admin, aloe, HeightPreset.exact, 1.5, canopy_width_m=0.35
    )
    assert (exact.canopy_height_m, exact.canopy_width_m) == (1.5, 0.35)
    assert exact.height_source is HeightSource.entered
    kept = await world.inventory.set_height(world.admin, aloe, HeightPreset.shelf)
    assert kept.canopy_width_m == 0.35  # None keeps the current width
    for call, field_, reason in (
        (world.inventory.set_height(world.admin, aloe, HeightPreset.exact), "exact_m", "out_of_range"),
        (world.inventory.set_height(world.admin, aloe, HeightPreset.exact, 9.0), "canopy_height_m", "exceeds_ceiling"),
        (world.inventory.set_height(world.admin, aloe, HeightPreset.floor, canopy_width_m=-1), "canopy_width_m", "out_of_range"),
    ):  # fmt: skip
        with pytest.raises(ValidationFailed) as err:
            await call
        assert (err.value.field, err.value.reason) == (field_, reason)


async def test_plant_revision_rises_on_species_status_position_and_archive_only(
    world: World,
) -> None:
    plant = PlantId(world.ids["monstera"])

    async def revisions() -> tuple[int, int]:
        p = await world.inventory.plant(plant)
        return p.revision, p.care_state_revision

    rev, care = await revisions()
    await world.inventory.update_facts(world.admin, plant, PlantFactsUpdate(nickname="Mo"))
    await world.inventory.set_fact_state(world.admin, plant, LazyFact.spot, FactState.unknown)
    async with world.uow.transaction() as tx:
        tx.no_event()
        await bump_care_state_revision(tx, plant)
    assert await revisions() == (rev, care + 1)  # none of those moved the plant revision
    steps = [
        world.inventory.set_species(world.admin, plant, SpeciesKey("monstera"), "Monstera", 0.9),
        world.inventory.place(
            world.admin,
            plant,
            PlacementInput(
                room_id=room_of(world, "bedroom"),
                x_m=1.0,
                y_m=1.0,
                height_preset=HeightPreset.floor,
            ),
        ),
        world.inventory.set_spot(world.admin, plant, None, SpotDistance.over_3m, SpotSide.centre),
        world.inventory.set_height(world.admin, plant, HeightPreset.shelf),
        world.inventory.archive(world.admin, plant),
        world.inventory.restore(world.admin, plant),
    ]
    for step in steps:
        await step
        rev += 1
        assert await revisions() == (rev, care + 1)
    async with world.uow.transaction() as tx:
        tx.no_event()
        await set_plant_status(tx, plant, PlantStatus.critical)
    assert await revisions() == (rev + 1, care + 1)


async def test_set_species_rules(world: World) -> None:
    plant = PlantId(world.ids["monstera"])
    updated = await world.inventory.set_species(
        world.admin,
        plant,
        SpeciesKey("ficus lyrata"),
        "Ficus lyrata",
        0.8,
        confirmed=True,
    )
    assert updated.species_confirmed and updated.species_key == "ficus lyrata"
    (event,) = (await world.events("species_set"))[-1:]
    assert (event.species_key, event.previous_key, event.confirmed) == (
        "ficus lyrata",
        "monstera deliciosa",
        True,
    )
    before = await world.outbox_count()
    await world.inventory.set_species(
        world.admin, plant, SpeciesKey("ficus lyrata"), "Ficus lyrata", 0.8, confirmed=True
    )
    assert await world.outbox_count() == before  # nothing changed
    with pytest.raises(ValidationFailed):
        await world.inventory.set_species(world.admin, plant, None, "x", 1.5)


async def test_a_helper_sets_the_species_of_their_plant_for_24_hours(world: World) -> None:
    room = await study(world)
    mine = await world.inventory.create_plant(
        world.helper, NewPlant(room_id=room.id, nickname="Pilea")
    )
    world.clock.advance(timedelta(hours=23, minutes=59))
    done = await world.inventory.set_species(
        world.helper, mine.id, SpeciesKey("pilea peperomioides"), "Pilea", 0.7
    )
    assert done.species_key == "pilea peperomioides"
    world.clock.advance(2 * MIN)  # 24 h 01 min after adding
    with pytest.raises(PermissionDenied):
        await world.inventory.set_species(world.helper, mine.id, SpeciesKey("ficus"), "Ficus", 0.7)
    assert (await world.inventory.plant(mine.id)).species_key == "pilea peperomioides"
    with pytest.raises(PermissionDenied):  # and never a plant another member added
        await world.inventory.set_species(
            world.helper, PlantId(world.ids["aloe"]), SpeciesKey("ficus"), "Ficus", 0.7
        )


async def test_lazy_facts_in_intake_order(world: World) -> None:
    plant = PlantId(world.ids["pelargonium"])
    states = await world.inventory.fact_states(plant)
    assert states[LazyFact.medium] is FactState.answered  # given when the plant was created
    for expected in (LazyFact.spot, LazyFact.height, LazyFact.last_watering):
        assert await world.inventory.next_missing_fact(plant) is expected
        await world.inventory.set_fact_state(world.admin, plant, expected, FactState.unknown)
    fact = LazyFact.new_to_home
    await world.inventory.set_fact_state(world.admin, plant, fact, FactState.skipped)
    assert await world.inventory.next_missing_fact(plant) is fact  # a skipped fact is asked again
    await world.inventory.set_fact_state(world.admin, plant, fact, FactState.answered)
    assert await world.inventory.next_missing_fact(plant) is None
    before = await world.outbox_count()
    await world.inventory.set_fact_state(world.admin, plant, fact, FactState.answered)
    assert await world.outbox_count() == before  # already in that state
    assert await world.inventory.missing_fact_count() >= 1  # the other plants still miss some


async def test_answer_facts_never_downgrades_an_answer_for_any_caller(world: World) -> None:
    """Rule 8, K1: the guard sits in the shared writer, not only in set_fact_state."""
    plant = PlantId(world.ids["pelargonium"])
    assert (await world.inventory.fact_states(plant))[LazyFact.medium] is FactState.answered
    async with world.uow.transaction() as tx:
        changed, resolved = await world.inventory._answer_facts(
            tx, world.admin, plant, {LazyFact.medium, LazyFact.spot}, FactState.skipped, None
        )
        tx.no_event()
    states = await world.inventory.fact_states(plant)
    assert states[LazyFact.medium] is FactState.answered  # kept
    assert states[LazyFact.spot] is FactState.skipped  # not answered before: written
    assert changed and resolved == ()


async def test_the_geometry_hash_follows_the_room_windows_and_placement(world: World) -> None:
    aloe = PlantId(world.ids["aloe"])
    first = await world.inventory.geometry_hash(aloe)
    assert first == await world.inventory.geometry_hash(aloe) and len(first) == 64
    await world.inventory.update_facts(world.admin, aloe, PlantFactsUpdate(nickname="Renamed"))
    assert await world.inventory.geometry_hash(aloe) == first  # a name is not geometry
    await world.inventory.set_height(world.admin, aloe, HeightPreset.shelf)
    moved = await world.inventory.geometry_hash(aloe)
    assert moved != first
    room = await world.inventory.room(room_of(world, "bedroom"))
    geometry = geometry_of(room).model_copy(update={"height_m": 2.8})
    await world.inventory.save_room(world.admin, room.id, room.revision, geometry)
    assert await world.inventory.geometry_hash(aloe) not in (first, moved)


async def test_canopy_height_from_the_plant_height_through_every_placement_write(
    world: World,
) -> None:
    aloe = (
        await world.inventory.create_plant(
            world.admin, NewPlant(room_id=room_of(world, "bedroom"), nickname="Ficus")
        )
    ).id
    world.clock.advance(MIN)
    await world.inventory.update_facts(
        world.admin,
        aloe,
        PlantFactsUpdate(pot_diameter_cm=18, pot_height_cm=16, plant_height_cm=60),
    )
    placed = len(await world.events("placement_changed"))
    # nothing was entered yet: the default height stays, and no placement is appended
    first = await world.inventory.placement_at(aloe, world.clock.now())
    assert first is not None and first.height_source is HeightSource.default
    assert len(await world.events("placement_changed")) == placed
    world.clock.advance(MIN)
    table = await world.inventory.set_height(world.admin, aloe, HeightPreset.table)
    assert table.canopy_height_m == 1.21  # 0.75 + 0.16 + 0.60 / 2
    world.clock.advance(MIN)
    window = WindowId(world.ids["bedroom_north"])
    spot = await world.inventory.set_spot(
        world.admin, aloe, window, SpotDistance.under_1m, SpotSide.centre
    )
    assert spot.canopy_height_m == 1.21 and spot.height_preset is HeightPreset.table
    # the plant grows: one placement, one placement_changed, one revision, the same transaction
    world.clock.advance(MIN)
    revision = (await world.inventory.plant(aloe)).revision
    placed = len(await world.events("placement_changed"))
    await world.inventory.update_facts(world.admin, aloe, PlantFactsUpdate(plant_height_cm=100))
    grown = await world.inventory.placement_at(aloe, world.clock.now())
    assert grown is not None and grown.id != spot.id and grown.canopy_height_m == 1.41
    assert (grown.x_m, grown.y_m, grown.window_id) == (spot.x_m, spot.y_m, spot.window_id)
    assert (grown.height_preset, grown.height_source) == (HeightPreset.table, HeightSource.preset)
    assert (grown.recorded_at, grown.effective_from) == (world.clock.now(), world.clock.now())
    assert len(await world.events("placement_changed")) == placed + 1
    assert (await world.inventory.plant(aloe)).revision == revision + 1
    # the same value, or a pot change that leaves the height as it is, appends nothing
    world.clock.advance(MIN)
    await world.inventory.update_facts(world.admin, aloe, PlantFactsUpdate(plant_height_cm=100))
    await world.inventory.update_facts(world.admin, aloe, PlantFactsUpdate(pot_size=PotSize.medium))
    assert len(await world.events("placement_changed")) == placed + 1
    assert (await world.inventory.placement_at(aloe, world.clock.now())) == grown
    # a move with no preset keeps the stand and follows the plant's height
    world.clock.advance(MIN)
    moved = await world.inventory.place(
        world.admin,
        aloe,
        PlacementInput(room_id=RoomId(world.ids["living_room"]), x_m=None, y_m=None),
    )
    assert moved.height_preset is HeightPreset.table and moved.canopy_height_m == 1.41
    # exact keeps what was entered
    world.clock.advance(MIN)
    exact = await world.inventory.set_height(world.admin, aloe, HeightPreset.exact, 0.5)
    await world.inventory.update_facts(world.admin, aloe, PlantFactsUpdate(plant_height_cm=20))
    assert (await world.inventory.placement_at(aloe, world.clock.now())) == exact


async def test_the_sill_stand_uses_the_nearest_window_and_caps_at_the_room_height(
    world: World,
) -> None:
    both = await world.inventory.create_room(
        world.admin,
        room_geometry(
            "Two sills",
            windows=(
                window_geometry(wall=Wall.C, sill_m=0.5, height_m=0.6),
                window_geometry(wall=Wall.A, sill_m=1.2, height_m=0.6),
            ),
        ),
    )
    low, high = (next(w for w in both.windows if w.wall is wall) for wall in (Wall.C, Wall.A))
    plant = await world.inventory.create_plant(
        world.admin,
        NewPlant(room_id=both.id, nickname="Sill", pot_height_cm=10, plant_height_cm=None),
    )
    await world.inventory.update_facts(world.admin, plant.id, PlantFactsUpdate(plant_height_cm=20))
    world.clock.advance(MIN)
    at_low = await world.inventory.set_spot(
        world.admin, plant.id, low.id, SpotDistance.sill, SpotSide.centre
    )
    assert at_low.height_source is HeightSource.default  # an estimate stays as it is
    world.clock.advance(MIN)
    sill = await world.inventory.set_height(world.admin, plant.id, HeightPreset.sill)
    assert sill.canopy_height_m == 0.5 + 0.10 + 0.10  # the sill of the window it stands at
    world.clock.advance(MIN)
    at_high = await world.inventory.set_spot(
        world.admin, plant.id, high.id, SpotDistance.sill, SpotSide.centre
    )
    assert at_high.canopy_height_m == 1.4  # 1.2 + 0.10 + 0.10
    world.clock.advance(MIN)
    await world.inventory.update_facts(world.admin, plant.id, PlantFactsUpdate(plant_height_cm=500))
    capped = await world.inventory.placement_at(plant.id, world.clock.now())
    assert (
        capped is not None and capped.canopy_height_m == both.height_m
    )  # 3.8 capped at the 2.6 m ceiling


@pytest.mark.parametrize("height", [1e9, float("inf")])
async def test_a_canopy_height_is_bounded_even_when_the_position_is_unknown(
    world: World, height: float
) -> None:
    room = await study(world)
    new = NewPlant(room_id=room.id, nickname="Fern")
    plant = await world.inventory.create_plant(world.admin, new)
    assert plant.placement is not None and plant.placement.x_m is None
    exact = PlacementInput(
        room_id=room.id,
        x_m=None,
        y_m=None,
        height_preset=HeightPreset.exact,
        canopy_height_m=height,
    )
    with pytest.raises(ValidationFailed):
        await world.inventory.place(world.admin, plant.id, exact)
    with pytest.raises(ValidationFailed):
        await world.inventory.set_height(world.admin, plant.id, HeightPreset.exact, height)


async def test_a_canopy_above_the_ceiling_is_refused_with_an_unknown_position(
    world: World,
) -> None:
    room = await study(world)
    plant = await world.inventory.create_plant(world.admin, NewPlant(room_id=room.id, nickname="F"))
    with pytest.raises(ValidationFailed) as err:
        await world.inventory.set_height(
            world.admin, plant.id, HeightPreset.exact, room.height_m + 1
        )
    assert (err.value.field, err.value.reason) == ("canopy_height_m", "exceeds_ceiling")
    ok = await world.inventory.set_height(world.admin, plant.id, HeightPreset.exact, 1.2)
    assert ok.canopy_height_m == 1.2


async def test_a_window_id_may_appear_once_in_a_saved_room(world: World) -> None:
    room = await world.inventory.room(room_of(world, "bedroom"))
    geometry = geometry_of(room)
    first = geometry.windows[0].model_copy(update={"offset_m": 0.0, "width_m": 0.2})
    twin = first.model_copy(update={"offset_m": 0.4})
    assert twin.id == first.id and twin.id is not None
    geometry = geometry.model_copy(update={"windows": (first, *geometry.windows[1:])})
    with pytest.raises(ValidationFailed) as err:
        await world.inventory.save_room(
            world.admin,
            room.id,
            room.revision,
            geometry.model_copy(update={"windows": (*geometry.windows, twin)}),
        )
    assert (err.value.field, err.value.reason) == (
        f"windows[{len(geometry.windows)}].id",
        "duplicate_window",
    )
