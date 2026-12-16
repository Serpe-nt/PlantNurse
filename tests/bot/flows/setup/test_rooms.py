"""Quick room setup: the compass keyboard, the indoor and the balcony questions, Cancel."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from plantnurse.domain.enums import (
    Compass8,
    ObstructionPreset,
    Railing,
    RoomKind,
    WindowSizePreset,
)
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.flows.setup.conftest import (
    add_room,
    assert_no_flow_state,
    assert_one_screen,
    compass_label,
    labels,
    say,
    tap,
    tap_exact,
    text_of,
)

DEGREES = {
    Compass8.n: 0,
    Compass8.ne: 45,
    Compass8.e: 90,
    Compass8.se: 135,
    Compass8.s: 180,
    Compass8.sw: 225,
    Compass8.w: 270,
    Compass8.nw: 315,
}


async def open_setup(h: Harness) -> None:
    await say(h, ADMIN, "/home")
    await tap(h, ADMIN, "Rooms")
    await tap(h, ADMIN, "Add room")
    assert "What is the room called?" in text_of(h, ADMIN)


def record_calls(obj: Any, method: str) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
    """Wrap a service method of a fake so the test sees what it received."""
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    original = getattr(obj, method)

    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        calls.append((args, kwargs))
        return await original(*args, **kwargs)

    setattr(obj, method, wrapper)
    return calls


async def test_the_eight_compass_buttons_map_to_their_degrees(home: Harness) -> None:
    h = home
    await open_setup(h)
    await tap(h, ADMIN, "Living room")
    await tap(h, ADMIN, "Indoor")
    shown = [t for t in labels(h, ADMIN) if "°" in t]
    assert sorted(shown) == sorted(compass_label(c) for c in Compass8)
    assert "Stand facing out of the window" in text_of(h, ADMIN)
    assert "phone's compass" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Cancel")
    before = {r.id for r in await h.world.services.inventory.rooms()}
    for facing, degrees in DEGREES.items():
        await open_setup(h)
        await add_room(h, name="Bedroom", facing=facing)
        rooms = [r for r in await h.world.services.inventory.rooms() if r.id not in before]
        assert len(rooms) == 1 and rooms[0].rotation_deg == degrees, facing
        before.add(rooms[0].id)


async def test_an_indoor_room_asks_direction_size_and_obstruction(home: Harness) -> None:
    h = home
    calls = record_calls(h.world.services.inventory, "quick_room")
    await open_setup(h)
    await tap(h, ADMIN, "Office")
    await tap(h, ADMIN, "Indoor")
    assert "Which way does it face?" in text_of(h, ADMIN)
    await tap_exact(h, ADMIN, compass_label(Compass8.w))
    assert "How big is the window?" in text_of(h, ADMIN)
    assert [x for x in labels(h, ADMIN) if x in ("Small", "Medium", "Large", "Balcony door")] == [
        "Small",
        "Medium",
        "Large",
        "Balcony door",
    ]
    await tap(h, ADMIN, "Balcony door")
    assert "What is outside the window?" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Heavily blocked")
    assert len(calls) == 1
    args, kwargs = calls[0]
    assert args[1:] == ("Office", Compass8.w)
    assert kwargs == {
        "window": WindowSizePreset.balcony_door,
        "obstruction": ObstructionPreset.heavily_blocked,
    }
    assert "Rooms" in text_of(h, ADMIN) and "Office" in text_of(h, ADMIN)  # back on the room list
    await assert_no_flow_state(h, ADMIN)
    assert_one_screen(h, ADMIN)


async def test_a_balcony_asks_exactly_direction_slab_and_railing(home: Harness) -> None:
    h = home
    calls = record_calls(h.world.services.inventory, "quick_outdoor")
    questions = (
        "Which way does it face?",
        "Is there a slab or balcony above?",
        "What is the railing like?",
    )
    asked: list[str] = []
    await open_setup(h)
    await tap(h, ADMIN, "Balcony")
    await tap(h, ADMIN, "Balcony or outdoor")
    answers: list[Callable[[], Awaitable[None]]] = [
        lambda: tap_exact(h, ADMIN, compass_label(Compass8.se)),
        lambda: tap(h, ADMIN, "No, open above"),
        lambda: tap(h, ADMIN, "Glass"),
    ]
    for answer in answers:
        asked.append(next(q for q in questions if q in text_of(h, ADMIN)))
        assert "window" not in text_of(h, ADMIN).lower().replace("out of the window", "")
        await answer()
    assert asked == list(questions)
    assert len(calls) == 1
    args, _ = calls[0]
    assert args[1:] == ("Balcony", Compass8.se, False, Railing.glass)
    room = (await h.world.services.inventory.rooms())[-1]
    assert room.kind is RoomKind.outdoor and room.outdoor is not None
    assert room.outdoor.slab_above is False and room.outdoor.railing is Railing.glass


async def test_every_question_screen_says_the_geometry_is_edited_in_the_mini_app(
    home: Harness,
) -> None:
    h = home
    await open_setup(h)
    assert "edited in the Mini App" in text_of(h, ADMIN)
    await tap(h, ADMIN, "Kitchen")
    assert "edited in the Mini App" in text_of(h, ADMIN)


async def test_a_typed_name_is_accepted_and_a_bad_one_asked_again(home: Harness) -> None:
    h = home
    await open_setup(h)
    await tap(h, ADMIN, "Type another name")
    assert "Type the room's name" in text_of(h, ADMIN)
    await say(h, ADMIN, "x" * 60)
    assert "Where is it?" in text_of(h, ADMIN)  # the name is checked when Inventory saves the room
    await tap(h, ADMIN, "Indoor")
    await tap_exact(h, ADMIN, compass_label(Compass8.n))
    await tap(h, ADMIN, "Small")
    await tap(h, ADMIN, "Open sky")
    assert "That name is too long" in text_of(h, ADMIN)
    assert "Type the room's name" in text_of(h, ADMIN)  # the next text is taken as the name
    assert len(await h.world.services.inventory.rooms()) == 3  # nothing was added
    await say(h, ADMIN, "Bathroom")
    assert "Bathroom is ready" in text_of(
        h, ADMIN
    )  # the other answers were kept; only the name was asked again
    assert len(await h.world.services.inventory.rooms()) == 4


async def test_cancel_at_every_question_leaves_no_state_and_one_screen(home: Harness) -> None:
    h = home
    s, n = "=" + compass_label(Compass8.s), "=" + compass_label(Compass8.n)  # "=": the whole label
    steps = [
        [],
        ["Living room"],
        ["Living room", "Indoor"],
        ["Living room", "Indoor", s],
        ["Living room", "Indoor", s, "Large"],
        ["Balcony", "Balcony or outdoor", n],
        ["Balcony", "Balcony or outdoor", n, "Yes, something"],
    ]
    for path in steps:
        await open_setup(h)
        for item in path:
            if item.startswith("="):
                await tap_exact(h, ADMIN, item[1:])
            else:
                await tap(h, ADMIN, item)
        await tap(h, ADMIN, "Cancel")
        await assert_no_flow_state(h, ADMIN)
        assert_one_screen(h, ADMIN)
        assert "Rooms" in text_of(h, ADMIN)  # back where the flow started
    await open_setup(h)
    await tap(h, ADMIN, "Type another name")
    await tap(h, ADMIN, "Cancel")
    await assert_no_flow_state(h, ADMIN)
    assert len(await h.world.services.inventory.rooms()) == 3


async def test_a_helper_cannot_open_room_setup_even_by_a_crafted_button(home: Harness) -> None:
    h = home
    await say(h, HELPER, "/home")
    rooms_before = len(await h.world.services.inventory.rooms())
    h.session.callback(HELPER, h.screen(HELPER).message_id, "cgo:fr")
    await h.pump()
    assert "Only the household admin can do that." in text_of(h, HELPER)
    assert len(await h.world.services.inventory.rooms()) == rooms_before
