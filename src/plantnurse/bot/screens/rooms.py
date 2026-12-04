"""Rooms: the list and one room with its plants and windows."""

from __future__ import annotations

from collections import Counter
from functools import partial

from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid, soft_visible
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.links import room_app_url
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import STATUS_MARK, STATUS_WORD
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    Button,
    NoParams,
    PlantParams,
    RoomParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import RoomKind, Wall

COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")
WALL_TURN = {Wall.A: 0.0, Wall.B: 90.0, Wall.C: 180.0, Wall.D: 270.0}  # clockwise from +y


def facing(rotation_deg: float, wall: Wall) -> str:
    """Compass name of a window's wall (a room's rotation is the azimuth of its +y axis)."""
    azimuth = (rotation_deg + WALL_TURN[wall]) % 360
    return COMPASS[int((azimuth + 22.5) // 45) % 8]


def count_word(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


class RoomsScreen(Screen[NoParams]):
    name = "rooms"
    code = "cr"
    params_model = NoParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        rooms = await ctx.deps.inventory.rooms()
        plants = await ctx.deps.inventory.plants()
        per_room = Counter(p.placement.room_id for p in plants if p.placement is not None)
        lines = ["🏠 <b>Rooms</b>"]
        if not rooms:
            lines.append("No rooms yet.")
        buttons: list[Button] = []
        for r in rooms:
            lines.append(f"<b>{esc(r.name)}</b> · {count_word(per_room[r.id], 'plant', 'plants')}")
            buttons.append(screen_button(reg, r.name, "room", RoomParams(room_id=r.id)))
        rows = list(grid(buttons))
        if ctx.actor.is_admin and reg.screen("room_setup") is not None:
            rows.append((screen_button(reg, "🆕 Add room", "room_setup"),))
        return View(text="\n".join(lines), rows=tuple(rows))


class RoomScreen(Screen[RoomParams]):
    name = "room"
    code = "cm"
    params_model = RoomParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: RoomParams) -> View:
        reg = registry_of(self._c)
        room = await ctx.deps.inventory.room(params.room_id)
        plants = await ctx.deps.inventory.plants_in_room(room.id)
        lines = [f"🏠 <b>{esc(room.name)}</b>"]
        if room.kind is RoomKind.outdoor:
            lines.append("Outdoors")
        else:
            seen = [facing(room.rotation_deg, w.wall) for w in room.windows]
            lines.append(
                f"{count_word(len(room.windows), 'window', 'windows')}"
                + (f" facing {', '.join(dict.fromkeys(seen))}" if seen else "")
            )
        lines.append(count_word(len(plants), "plant", "plants"))
        rows: list[tuple[Button, ...]] = []
        for p in plants:
            lines.append(f"{STATUS_MARK[p.status]} {esc(p.nickname)} · {STATUS_WORD[p.status]}")
            rows.append(
                (
                    screen_button(
                        reg,
                        f"{STATUS_MARK[p.status]} {p.nickname}",
                        "plant_card",
                        PlantParams(plant_id=p.id),
                    ),
                )
            )
        actions: list[Button] = []
        for action in reg.entries("room_actions"):
            if action.visible is not None and not soft_visible(
                "room_actions", action.key, partial(action.visible, ctx, room)
            ):
                continue
            target = reg.screen(action.screen) if action.screen is not None else None
            if action.screen is not None and target is not None:
                actions.append(  # the target's own params model, as card_actions do
                    screen_button(
                        reg,
                        action.label,
                        action.screen,
                        target.params_model.model_validate({"room_id": int(room.id)}),
                        intent=action.intent,
                    )
                )
            elif action.callback is not None:
                actions.append(
                    Button(
                        label=action.label,
                        intent=action.intent,
                        callback_data=action.callback(room),
                    )
                )
        rows.extend(grid(actions))
        url = room_app_url(ctx.deps.settings, room.id)
        if url is not None:
            rows.append((Button(label="📱 Open in app", web_app=url),))
        return View(text="\n".join(lines), rows=tuple(rows))
