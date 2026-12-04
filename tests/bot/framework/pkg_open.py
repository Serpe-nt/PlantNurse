"""A test sub-package for the navigator's on_open rule (bot-framework.md section 8 rule 13)."""

from __future__ import annotations

from typing import Any

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.domain.bot_framework import (
    BotExtensions,
    Button,
    HomeMenuEntry,
    NoParams,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)

OPENED: list[str] = []  # the name of each screen whose on_open ran, in order


class PageParams(ScreenParams):
    page: int = 0


class RefreshCb(CallbackData, prefix="trf"):
    pass


class Base(Screen[PageParams]):
    params_model = PageParams

    async def on_open(self, ctx: ScreenContext, params: PageParams) -> None:
        OPENED.append(self.name)


class ScreenA(Base):
    name = "topena"
    code = "toa"

    def __init__(self, container: Any) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PageParams) -> View:
        reg = registry_of(self._c)
        return View(
            text=f"screen A page {params.page}",
            rows=(
                (screen_button(reg, "Next page", "topena", PageParams(page=params.page + 1)),),
                (screen_button(reg, "To B", "topenb"),),
                (Button(label="Redraw", callback_data=RefreshCb().pack()),),
            ),
        )


class ScreenB(Base):
    name = "topenb"
    code = "tob"

    def __init__(self, container: Any) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PageParams) -> View:
        reg = registry_of(self._c)
        return View(
            text="screen B",
            rows=(
                (screen_button(reg, "To A", "topena"),),
                (screen_button(reg, "Open fails", "topenx"),),
                (screen_button(reg, "Render fails", "topeny"),),
            ),
        )


class OpenFails(Screen[NoParams]):
    name = "topenx"
    code = "tox"
    params_model = NoParams

    async def on_open(self, ctx: ScreenContext, params: NoParams) -> None:
        raise RuntimeError("on_open failed")

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        return View(text="never shown")


class RenderFails(Screen[NoParams]):
    name = "topeny"
    code = "toy"
    params_model = NoParams

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        raise RuntimeError("render failed")


def register_bot(ext: BotExtensions) -> None:
    router = Router(name="topen")

    @router.callback_query(RefreshCb.filter())
    async def redraw(query: CallbackQuery, nav: Navigator) -> None:
        await nav.refresh()

    ext.routers.add(router)
    ext.callbacks.add(RefreshCb)
    for screen in (ScreenA(ext.container), ScreenB(ext.container), OpenFails(), RenderFails()):
        ext.screens.add(screen)
    ext.home_menu.add(HomeMenuEntry(key="topena", label="Screen A", screen="topena", order=100))
