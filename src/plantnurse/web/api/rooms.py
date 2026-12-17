"""GET /api/rooms, GET /api/rooms/{room_id}, PUT /api/rooms/{room_id} (web-api.md 10.6-10.8)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from plantnurse.domain.actor import Actor
from plantnurse.domain.errors import Conflict, ValidationFailed
from plantnurse.domain.ids import RoomId
from plantnurse.domain.services import Inventory
from plantnurse.web.deps import admin_only, provide
from plantnurse.web.geometry_models import (
    RoomOut,
    RoomSaveIn,
    RoomsOut,
    geometry_from_request,
    mapped,
    room_out,
    rooms_out,
)
from plantnurse.web.models import BoundedId

router = APIRouter()


async def load_room_out(inventory: Inventory, room_id: RoomId) -> RoomOut:
    room = await inventory.room(room_id)
    return room_out(room, await inventory.plants(room_id=room_id))


@router.get("/api/rooms")
async def list_rooms(inventory: Annotated[Inventory, Depends(provide(Inventory))]) -> RoomsOut:
    rooms = await inventory.rooms()
    return rooms_out(rooms, {r.id: await inventory.plants(room_id=r.id) for r in rooms})


@router.get("/api/rooms/{room_id}")
async def read_room(
    room_id: BoundedId, inventory: Annotated[Inventory, Depends(provide(Inventory))]
) -> RoomOut:
    return await load_room_out(inventory, RoomId(room_id))


@router.put("/api/rooms/{room_id}")
async def save_room(
    room_id: BoundedId,
    body: RoomSaveIn,
    actor: Annotated[Actor, Depends(admin_only("save_room"))],
    inventory: Annotated[Inventory, Depends(provide(Inventory))],
) -> RoomOut:
    rid = RoomId(room_id)
    stored = await inventory.room(rid)
    geometry = geometry_from_request(
        stored, body.room, await inventory.plants(room_id=rid, include_archived=True)
    )
    try:
        await inventory.save_room(actor, rid, body.expected_revision, geometry)
    except Conflict as stale:
        raise Conflict(stale.reason, current=await load_room_out(inventory, rid)) from None
    except ValidationFailed as invalid:
        raise mapped(invalid, "room") from None
    return await load_room_out(inventory, rid)
