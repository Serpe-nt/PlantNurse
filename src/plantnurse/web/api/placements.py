"""PUT /api/rooms/{room_id}/placements (web-api.md 10.9)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from plantnurse.domain.actor import Actor
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import RoomId
from plantnurse.domain.services import Inventory, PlacementInput
from plantnurse.web.api.rooms import load_room_out
from plantnurse.web.deps import admin_only, provide
from plantnurse.web.geometry_models import (
    PlacementsIn,
    RoomOut,
    check_placements,
    same_placement,
)
from plantnurse.web.models import BoundedId

router = APIRouter()


@router.put("/api/rooms/{room_id}/placements")
async def place_plants(
    room_id: BoundedId,
    body: PlacementsIn,
    actor: Annotated[Actor, Depends(admin_only("place"))],
    inventory: Annotated[Inventory, Depends(provide(Inventory))],
) -> RoomOut:
    rid = RoomId(room_id)
    # only an entry that keeps its height needs the plant before validation: its kept height is checked
    kept = {
        p.plant_id: await inventory.plant(p.plant_id)
        for p in body.placements
        if p.height_preset is None
    }
    check_placements(await inventory.room(rid), body, kept)
    for i, p in enumerate(body.placements):
        plant = kept.get(p.plant_id) or await inventory.plant(p.plant_id)
        if same_placement(plant.placement, rid, p):
            continue  # a retried request writes nothing new
        try:
            await inventory.place(
                actor,
                p.plant_id,
                PlacementInput(
                    room_id=rid,
                    x_m=p.x_m,
                    y_m=p.y_m,
                    height_preset=p.height_preset,
                    canopy_height_m=p.canopy_height_m,
                    canopy_width_m=p.canopy_width_m,
                ),
            )
        except ValidationFailed as invalid:
            field = "canopy_height_m" if invalid.field == "exact_m" else invalid.field
            raise ValidationFailed(f"placements.{i}.{field}", invalid.reason) from None
    return await load_room_out(inventory, rid)
