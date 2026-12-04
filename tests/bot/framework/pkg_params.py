"""Screens whose params models extend the base ones, to see that actions open with the target's own model."""

from __future__ import annotations

from plantnurse.domain.bot_framework import (
    BotExtensions,
    OccurrenceParams,
    RoomAction,
    RoomParams,
    Screen,
    ScreenContext,
    View,
)


class PagedRoomParams(RoomParams):
    page: int = 0


class PagedSheetParams(OccurrenceParams):
    page: int = 0


class RoomToolScreen(Screen[PagedRoomParams]):
    name = "tproom"
    code = "tpr"
    params_model = PagedRoomParams

    async def render(self, ctx: ScreenContext, params: PagedRoomParams) -> View:
        return View(text=f"room tool {params.room_id} page {params.page}")


class SheetScreen(Screen[PagedSheetParams]):
    name = "tpsheet"
    code = "tps"
    params_model = PagedSheetParams

    async def render(self, ctx: ScreenContext, params: PagedSheetParams) -> View:
        return View(text=f"sheet {params.occurrence_id} page {params.page}")


def register_bot(ext: BotExtensions) -> None:
    ext.screens.add(RoomToolScreen())
    ext.screens.add(SheetScreen())
    ext.task_sheet.set("tpsheet")
    ext.room_actions.add(
        RoomAction(key="tproom", label="Paged room tool", order=1, screen="tproom")
    )
