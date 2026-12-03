"""Test helpers: pictures with and without metadata, a second helper member, a quick room."""

from __future__ import annotations

import io

from PIL import Image

from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.enums import Compass8, ObstructionPreset, Role, WindowSizePreset
from plantnurse.domain.ids import RoomId
from plantnurse.domain.services import Room, RoomGeometry, WindowInput
from tests.services.conftest import World


def jpeg(size: tuple[int, int], color: tuple[int, int, int], **save: object) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "JPEG", **save)
    return out.getvalue()


def png_of(size: tuple[int, int], color: tuple[int, int, int]) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, "PNG")
    return out.getvalue()


async def second_helper(world: World, telegram_user_id: int = 555001) -> Actor:
    invite = await world.users.create_invite(world.admin)
    member = await world.users.redeem_invite(invite.code, telegram_user_id, "Robin")
    return member_actor(member.id, Role.helper)


async def study(world: World) -> Room:
    """A medium room facing south with one medium window, outside the canonical household."""
    return await world.inventory.quick_room(
        world.admin,
        "Study",
        Compass8.s,
        window=WindowSizePreset.medium,
        obstruction=ObstructionPreset.open_sky,
    )


def room_id(world: World, key: str) -> RoomId:
    return RoomId(world.ids[key])


def geometry_of(room: Room) -> RoomGeometry:
    """The geometry that saves a room unchanged (windows keep their IDs)."""
    return RoomGeometry(
        name=room.name,
        kind=room.kind,
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
        wall_reflectance=room.wall_reflectance,
        outdoor=room.outdoor,
        windows=tuple(WindowInput(**w.model_dump(exclude={"room_id"})) for w in room.windows),
    )
