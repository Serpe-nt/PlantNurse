"""A plant's outdoor point from its room and placement agrees with T11's own constructor."""

from __future__ import annotations

import numpy as np
import pytest

from plantnurse.domain.enums import Compass8, Railing
from plantnurse.light.outdoor import outdoor_point_from_answers
from plantnurse.weather.outdoor import beam_reaches, outdoor_point_of
from tests.weather.conftest import World


@pytest.mark.parametrize("facing", [Compass8.n, Compass8.se, Compass8.s, Compass8.w])
@pytest.mark.parametrize(
    ("slab", "railing"),
    [(False, Railing.none), (True, Railing.glass), (True, Railing.solid), (False, Railing.open)],
)
async def test_the_point_equals_the_one_t11_builds_from_the_same_answers(
    world: World, facing: Compass8, slab: bool, railing: Railing
) -> None:
    room = await world.outdoor_room(facing, slab, railing)
    plant = await world.outdoor_plant(room=room)
    assert plant.placement is not None
    point = outdoor_point_of(room, plant.placement)
    assert point == outdoor_point_from_answers(facing, slab, railing)


def test_a_slab_at_or_below_the_canopy_does_not_shade_the_plant() -> None:
    from types import SimpleNamespace as NS

    setup = NS(
        slab_above=True,
        slab_height_m=2.1,
        slab_depth_m=1.0,
        railing=Railing.none,
        railing_distance_m=0.0,
        railing_height_m=0.0,
    )
    room = NS(rotation_deg=0.0, outdoor=setup)
    az, el = np.array([0.0]), np.array([40.0])
    above = outdoor_point_of(room, NS(y_m=0.8, canopy_height_m=2.5))  # type: ignore[arg-type]
    assert above is not None and above.slab is None
    assert beam_reaches(above, az, el) is True
    under = outdoor_point_of(room, NS(y_m=0.8, canopy_height_m=0.5))  # type: ignore[arg-type]
    assert under is not None and under.slab is not None
    assert (
        beam_reaches(under, az, np.array([85.0])) is False
    )  # a steep ray from under the slab hits it


async def test_a_plant_without_a_y_position_has_no_point(world: World) -> None:
    room = await world.outdoor_room()
    plant = await world.outdoor_plant(room=room)
    assert plant.placement is not None
    assert outdoor_point_of(room, plant.placement.model_copy(update={"y_m": None})) is None


async def test_a_solid_railing_hides_a_low_sun_a_glass_one_lets_it_through(world: World) -> None:
    low_sun = (np.array([180.0]), np.array([10.0]))
    for railing, reached in ((Railing.solid, False), (Railing.glass, True), (Railing.none, True)):
        room = await world.outdoor_room(Compass8.s, False, railing)
        plant = await world.outdoor_plant(room=room)
        assert plant.placement is not None
        point = outdoor_point_of(room, plant.placement)
        assert beam_reaches(point, *low_sun) is reached, railing


async def test_beam_reaches_needs_one_substep_with_the_sun_up_and_unblocked(world: World) -> None:
    room = await world.outdoor_room(Compass8.s)
    plant = await world.outdoor_plant(room=room)
    assert plant.placement is not None
    point = outdoor_point_of(room, plant.placement)
    az = np.full(12, 180.0)
    below = np.full(12, -3.0)
    assert beam_reaches(point, az, below) is False
    one_up = below.copy()
    one_up[7] = 25.0
    assert beam_reaches(point, az, one_up) is True
    behind_building = np.full(12, 0.0)  # sun in the north: behind a south-facing balcony's wall
    assert beam_reaches(point, behind_building, np.full(12, 30.0)) is False
