"""GET and PUT /api/plants/{plant_id}/outdoor (web-api.md 10.10)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import HeightPreset, HeightSource, RoomKind
from plantnurse.domain.errors import Conflict, NotFound, ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import RoomFrame, validate_position
from plantnurse.domain.presets import OUTDOOR_FIRST_PLACEMENT_Y_M
from plantnurse.domain.services import (
    Inventory,
    Placement,
    PlacementInput,
    Plant,
    Room,
    RoomGeometry,
)
from plantnurse.web.deps import admin_only, provide
from plantnurse.web.geometry_models import (
    OutdoorSpotIn,
    OutdoorSpotOut,
    mapped,
    outdoor_setup,
    plant_ref,
)
from plantnurse.web.models import BoundedId

router = APIRouter()


async def _spot_of(inventory: Inventory, plant_id: PlantId) -> tuple[Plant, Placement, Room]:
    plant = await inventory.plant(plant_id)
    placement = plant.placement
    if placement is None:
        raise NotFound("outdoor_spot", plant_id)
    room = await inventory.room(placement.room_id)
    if room.kind is not RoomKind.outdoor or room.outdoor is None:
        raise NotFound("outdoor_spot", plant_id)
    return plant, placement, room


async def load_spot_out(inventory: Inventory, plant_id: PlantId) -> OutdoorSpotOut:
    _, placement, room = await _spot_of(inventory, plant_id)
    setup = room.outdoor
    assert setup is not None
    others = await inventory.plants(room_id=room.id)
    return OutdoorSpotOut(
        plant_id=plant_id,
        room_id=room.id,
        room_name=room.name,
        room_revision=room.revision,
        facing_deg=room.rotation_deg,
        distance_m=OUTDOOR_FIRST_PLACEMENT_Y_M if placement.y_m is None else placement.y_m,
        canopy_height_m=placement.canopy_height_m,
        height_is_estimate=placement.height_source is HeightSource.default,
        slab_above=setup.slab_above,
        slab_height_m=setup.slab_height_m,
        slab_depth_m=setup.slab_depth_m,
        railing=setup.railing,
        railing_height_m=setup.railing_height_m,
        railing_distance_m=setup.railing_distance_m,
        shared_with=tuple(plant_ref(p) for p in others if p.id != plant_id),
    )


_POSITION_FIELDS = {"y_m": "distance_m", "exact_m": "canopy_height_m"}


def _named(error: ValidationFailed) -> ValidationFailed:
    """The request's name for a field a service or the position rule reported."""
    field = mapped(error, "").field
    return ValidationFailed(_POSITION_FIELDS.get(field, field), error.reason)


@router.get("/api/plants/{plant_id}/outdoor")
async def read_spot(
    plant_id: BoundedId, inventory: Annotated[Inventory, Depends(provide(Inventory))]
) -> OutdoorSpotOut:
    return await load_spot_out(inventory, PlantId(plant_id))


@router.put("/api/plants/{plant_id}/outdoor")
async def save_spot(
    plant_id: BoundedId,
    body: OutdoorSpotIn,
    actor: Annotated[Actor, Depends(admin_only("save_spot"))],
    inventory: Annotated[Inventory, Depends(provide(Inventory))],
) -> OutdoorSpotOut:
    pid = PlantId(plant_id)
    _, placement, room = await _spot_of(inventory, pid)
    setup = outdoor_setup(body, "")
    x = room.width_m / 2 if placement.x_m is None else placement.x_m
    frame = RoomFrame(
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=body.facing_deg,
    )
    new_height = (
        body.canopy_height_m is not None and body.canopy_height_m != placement.canopy_height_m
    )
    try:
        validate_position(
            frame,
            x,
            body.distance_m,
            placement.canopy_height_m if body.canopy_height_m is None else body.canopy_height_m,
        )
    except ValidationFailed as invalid:
        raise _named(invalid) from None
    current_distance = OUTDOOR_FIRST_PLACEMENT_Y_M if placement.y_m is None else placement.y_m
    try:
        if body.facing_deg != room.rotation_deg or setup != room.outdoor:
            await inventory.save_room(
                actor,
                room.id,
                body.expected_room_revision,
                RoomGeometry(
                    name=room.name,
                    kind=room.kind,
                    width_m=room.width_m,
                    depth_m=room.depth_m,
                    height_m=room.height_m,
                    rotation_deg=body.facing_deg,
                    wall_reflectance=room.wall_reflectance,
                    outdoor=setup,
                ),
            )
        # a placement without coordinates shows the default distance: saving it must place the plant
        if (
            placement.x_m is None
            or placement.y_m is None
            or body.distance_m != current_distance
            or new_height
        ):
            # no new height: the placement keeps its height, preset and source (an estimate stays one)
            await inventory.place(
                actor,
                pid,
                PlacementInput(
                    room_id=room.id,
                    x_m=x,
                    y_m=body.distance_m,
                    height_preset=HeightPreset.exact if new_height else None,
                    canopy_height_m=body.canopy_height_m if new_height else None,
                    canopy_width_m=placement.canopy_width_m,
                ),
            )
    except Conflict as stale:
        raise Conflict(stale.reason, current=await load_spot_out(inventory, pid)) from None
    except ValidationFailed as invalid:
        raise _named(invalid) from None
    return await load_spot_out(inventory, pid)
