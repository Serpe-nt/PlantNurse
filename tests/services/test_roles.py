"""The role matrix: every mutating method called as admin, helper, stranger and system actor."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import pytest

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    Compass8,
    FactState,
    HeightPreset,
    LazyFact,
    ObstructionPreset,
    PhotoSource,
    Railing,
    RoomKind,
    SpotDistance,
    SpotSide,
    ViewType,
    WindowSizePreset,
)
from plantnurse.domain.errors import PermissionDenied
from plantnurse.domain.ids import (
    AttachmentId,
    InviteId,
    MemberId,
    PlantId,
    RoomId,
    SpeciesKey,
    WindowId,
)
from plantnurse.domain.services import (
    NewPlant,
    PlacementInput,
    PlantFactsUpdate,
    RoomGeometry,
    SettingsUpdate,
    WindowInput,
)
from tests.contracts.services import actors, png
from tests.fakes.household import LOCATION
from tests.services.conftest import World

Go = Callable[[], Awaitable[Any]]
Prepare = Callable[[World, Actor], Awaitable[Go]]
ADMIN, HELPER, STRANGER, SYSTEM = "admin", "helper", "stranger", "system"


@dataclass(frozen=True)
class Case:
    name: str
    allowed: frozenset[str]
    prepare: Prepare
    writes: bool = True  # False: writes no event (a role-checked read, or an exempt call)


CASES: list[Case] = []


def case(name: str, *allowed: str, writes: bool = True) -> Callable[[Prepare], Prepare]:
    def register(fn: Prepare) -> Prepare:
        CASES.append(Case(name, frozenset(allowed), fn, writes))
        return fn

    return register


def _plant(w: World) -> PlantId:
    return PlantId(w.ids["aloe"])  # added by the admin: a helper did not add it


def _uploader(w: World, who: Actor) -> Actor:
    return who if who.can_log_care else w.admin


# -- users and household ----------------------------------------------------------------------------


@case("create_invite", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.users.create_invite(who)


@case("pending_invites", ADMIN, writes=False)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.users.pending_invites(who)


@case("revoke_invite", ADMIN)
async def _(w: World, who: Actor) -> Go:
    invite = await w.users.create_invite(w.admin)
    return lambda: w.users.revoke_invite(who, InviteId(invite.invite_id))


@case("remove_member", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.users.remove_member(who, MemberId(w.ids["anna"]), purge_conversations=False)


@case("request_conversation_purge", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.users.request_conversation_purge(who, MemberId(w.ids["anna"]))


@case("set_switches", ADMIN, HELPER)
async def _(w: World, who: Actor) -> Go:
    target = who.member_id if who.member_id is not None else MemberId(w.ids["anna"])
    return lambda: w.users.set_switches(who, target, care_messages=False)


@case("update_settings", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.household.update_settings(who, SettingsUpdate(quiet_week_note_on=False))


@case("set_location", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.household.set_location(who, LOCATION.model_copy(update={"city": "Potsdam"}))


@case("clear_location", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.household.clear_location(who)


# -- inventory --------------------------------------------------------------------------------------


@case("create_room", ADMIN)
async def _(w: World, who: Actor) -> Go:
    geometry = RoomGeometry(
        name="Hall", kind=RoomKind.indoor, width_m=3, depth_m=3, height_m=2.5, rotation_deg=0
    )
    return lambda: w.inventory.create_room(who, geometry)


@case("quick_room", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.quick_room(
        who,
        "Study",
        Compass8.s,
        window=WindowSizePreset.medium,
        obstruction=ObstructionPreset.open_sky,
    )


@case("quick_outdoor", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.quick_outdoor(who, "Terrace", Compass8.w, True, Railing.glass)


@case("save_room", ADMIN)
async def _(w: World, who: Actor) -> Go:
    room = await w.inventory.room(RoomId(w.ids["bedroom"]))
    geometry = RoomGeometry(
        name="Bedroom 2",
        kind=room.kind,
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
        windows=tuple(WindowInput(**w_.model_dump(exclude={"room_id"})) for w_ in room.windows),
    )
    return lambda: w.inventory.save_room(who, room.id, room.revision, geometry)


@case("create_plant", ADMIN, HELPER)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.create_plant(
        who, NewPlant(room_id=RoomId(w.ids["bedroom"]), nickname="Pilea")
    )


@case("update_facts", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.update_facts(who, _plant(w), PlantFactsUpdate(pot_diameter_cm=18))


@case("set_species", ADMIN, SYSTEM)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.set_species(who, _plant(w), SpeciesKey("aloe"), "Aloe", 0.5)


@case("set_spot", ADMIN)
async def _(w: World, who: Actor) -> Go:
    window = WindowId(w.ids["bedroom_north"])
    return lambda: w.inventory.set_spot(
        who, _plant(w), window, SpotDistance.under_1m, SpotSide.centre
    )


@case("set_height", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.set_height(who, _plant(w), HeightPreset.shelf)


@case("place", ADMIN)
async def _(w: World, who: Actor) -> Go:
    placement = PlacementInput(
        room_id=RoomId(w.ids["bedroom"]), x_m=1.0, y_m=1.0, height_preset=HeightPreset.floor
    )
    return lambda: w.inventory.place(who, _plant(w), placement)


@case("archive", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.archive(who, _plant(w))


@case("restore", ADMIN)
async def _(w: World, who: Actor) -> Go:
    await w.inventory.archive(w.admin, _plant(w))
    return lambda: w.inventory.restore(who, _plant(w))


@case("purge", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.purge(who, _plant(w))


@case("set_fact_state", ADMIN)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.inventory.set_fact_state(who, _plant(w), LazyFact.spot, FactState.unknown)


# -- photos -----------------------------------------------------------------------------------------


@case("add_photo", ADMIN, HELPER)
async def _(w: World, who: Actor) -> Go:
    return lambda: w.photos.add(
        who, _plant(w), png(), source=PhotoSource.timeline, operation_id="role-add"
    )


@case("link_photo", ADMIN, HELPER)
async def _(w: World, who: Actor) -> Go:
    photo = await w.photos.add(
        _uploader(w, who), None, png(), source=PhotoSource.identification, operation_id="role-link"
    )
    return lambda: w.photos.link(who, (AttachmentId(photo.id),), _plant(w))


@case("set_view_type", SYSTEM, writes=False)  # exempt from events: services.md rule 2
async def _(w: World, who: Actor) -> Go:
    photo = await w.photos.add(
        w.admin, _plant(w), png(), source=PhotoSource.diagnosis, operation_id="role-view"
    )
    return lambda: w.photos.set_view_type(who, AttachmentId(photo.id), ViewType.close_up)


@case("delete_photo", ADMIN, HELPER)
async def _(w: World, who: Actor) -> Go:
    photo = await w.photos.add(
        _uploader(w, who), _plant(w), png(), source=PhotoSource.timeline, operation_id="role-del"
    )
    return lambda: w.photos.delete(who, AttachmentId(photo.id))


def test_every_mutating_method_is_in_the_table() -> None:
    names = {c.name for c in CASES}
    mutating = {
        "create_invite", "revoke_invite", "remove_member", "request_conversation_purge",
        "set_switches", "update_settings", "set_location", "clear_location", "create_room",
        "quick_room", "quick_outdoor", "save_room", "create_plant", "update_facts", "set_species",
        "set_spot", "set_height", "place", "archive", "restore", "purge", "set_fact_state",
        "add_photo", "link_photo", "set_view_type", "delete_photo",
    }  # fmt: skip
    assert mutating <= names


@pytest.mark.parametrize("who", [ADMIN, HELPER, STRANGER, SYSTEM])
@pytest.mark.parametrize("op", CASES, ids=lambda c: c.name)
async def test_role_matrix(world: World, op: Case, who: str) -> None:
    actor = actors(world)[who]
    go = await op.prepare(world, actor)
    before = await world.outbox_count()
    if who in op.allowed:
        await go()
        assert await world.outbox_count() == before + (
            1 if op.writes else 0
        )  # one event per mutation
    else:
        with pytest.raises(PermissionDenied):
            await go()
        assert await world.outbox_count() == before  # a refused call writes nothing
