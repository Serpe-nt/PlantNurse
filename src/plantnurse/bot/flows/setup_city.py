"""The city flow, shared by onboarding and Settings: type a name, pick a candidate, confirm."""

from __future__ import annotations

import logging
from hashlib import blake2s
from typing import Annotated, Any, Final

from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from pydantic import Field

from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.flows.setup_common import (
    SetupFlow,
    StaleSetupGuard,
    cancel_button,
    read_flow,
    require_admin,
)
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import NotAvailable, ValidationFailed
from plantnurse.domain.light_weather import GeocodeCandidate

logger = logging.getLogger(__name__)

NOT_FOUND_NOTICE: Final = COPY.t(
    Language.en, "city.not_found"
)  # English; the flow draws them per reader
BAD_TEXT_NOTICE: Final = COPY.t(Language.en, "city.bad_text")
DOWN_NOTICE: Final = COPY.t(Language.en, "city.down")
CITY_LINE: Final = COPY.t(Language.en, "city.line")


class CityPickParams(ScreenParams):
    key: Annotated[str, Field(max_length=16)] = ""  # a candidate's key; empty shows the list


class CityEnter(CallbackData, prefix="fce"):
    """Start (or restart) the search: wait for the city name as text."""


class CityConfirm(CallbackData, prefix="fcy"):
    key: Annotated[str, Field(max_length=16)]


class CityClear(CallbackData, prefix="fcz"):
    """Use no city: light and weather then say they are not available."""


def candidate_key(c: GeocodeCandidate) -> str:
    """A stable identifier of a candidate: a short digest of all its fields (equal coordinates differ by name)."""
    return blake2s(c.model_dump_json().encode(), digest_size=6).hexdigest()


def _legacy_key(c: GeocodeCandidate) -> str:
    """The key 1.0.0 wrote into its buttons: coordinates in hundredths of a degree."""
    return f"{round(c.latitude * 100)}_{round(c.longitude * 100)}"


def find_candidate(cands: list[GeocodeCandidate], key: str) -> GeocodeCandidate | None:
    """The candidate a button's key names; a 1.0.0 coordinate key still in a chat is read too."""
    return next((c for c in cands if candidate_key(c) == key), None) or next(
        (c for c in cands if _legacy_key(c) == key), None
    )


def place_name(c: GeocodeCandidate) -> str:
    parts = [c.city, c.region, c.country]
    return ", ".join(dict.fromkeys(p for p in parts if p))


def _candidates(data: dict[str, Any]) -> list[GeocodeCandidate]:
    return [GeocodeCandidate.model_validate(item) for item in data.get("cands", [])]


class CityPickScreen(Screen[CityPickParams]):
    name = "city_pick"
    code = "fcp"
    params_model = CityPickParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: CityPickParams) -> View:
        reg = registry_of(self._c)
        state, data = await read_flow(self._c, ctx.chat_id)
        cands = _candidates(data)
        lang = ctx.lang
        head = COPY.t(lang, "city.head")
        line = COPY.t(lang, "city.line")
        cancel = (cancel_button(lang),)
        if state == SetupFlow.city_text.state:
            text = COPY.t(lang, "city.type", head=head, line=line)
            return View(text=text, rows=(cancel,), back=False)
        chosen = find_candidate(cands, params.key)
        if chosen is not None:
            text = COPY.t(lang, "city.confirm", head=head, place=esc(place_name(chosen)), line=line)
            rows = (
                (
                    Button(
                        label=COPY.t(lang, "city.yes"),
                        intent=ButtonIntent.main,
                        callback_data=CityConfirm(key=params.key).pack(),
                    ),
                ),
                (screen_button(reg, COPY.t(lang, "city.other"), "city_pick"),),
                cancel,
            )
            return View(text=text, rows=rows, back=False)
        if cands:
            choices = tuple(
                (
                    screen_button(
                        reg, place_name(c), "city_pick", CityPickParams(key=candidate_key(c))
                    ),
                )
                for c in cands
            )
            text = COPY.t(lang, "city.which", head=head)
            again = Button(
                label=COPY.t(lang, "city.search_again"), callback_data=CityEnter().pack()
            )
            return View(text=text, rows=(*choices, (again,), cancel), back=False)
        text = COPY.t(lang, "city.tap_search", head=head, line=line)
        search = Button(
            label=COPY.t(lang, "city.search"),
            intent=ButtonIntent.main,
            callback_data=CityEnter().pack(),
        )
        return View(text=text, rows=((search,), cancel), back=False)


async def search(
    deps: BotDeps, text: str, lang: Language = Language.en
) -> tuple[list[GeocodeCandidate], str | None]:
    """Up to five candidates for the typed text, or a notice saying why there are none."""
    try:
        found = await deps.weather.search(text)
    except ValidationFailed:
        return [], COPY.t(lang, "city.bad_text")
    except NotAvailable:
        return [], COPY.t(lang, "city.down")
    return list(found), None if found else COPY.t(lang, "city.not_found")


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_city")
    router.message.outer_middleware(StaleSetupGuard())
    container = ext.container

    @router.callback_query(CityEnter.filter())
    async def on_enter(
        query: CallbackQuery, state: FSMContext, nav: Navigator, actor: Actor
    ) -> None:
        require_admin(actor, "city_search")  # before any flow state is set
        await state.set_state(SetupFlow.city_text)
        await state.update_data(cands=[])
        await nav.open("city_pick")

    @router.message(SetupFlow.city_text, F.text)
    async def on_text(
        message: Message, state: FSMContext, nav: Navigator, deps: BotDeps, ctx: ScreenContext
    ) -> None:
        found, notice = await search(deps, message.text or "", ctx.lang)
        if notice is not None:
            await nav.refresh(notice=notice)  # still waiting for a city name
            return
        await state.set_state(None)
        await state.update_data(cands=[c.model_dump(mode="json") for c in found])
        await nav.refresh()

    @router.callback_query(CityConfirm.filter())
    async def on_confirm(
        query: CallbackQuery,
        callback_data: CityConfirm,
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        require_admin(actor, "city_confirm")
        data = await state.get_data()
        chosen = find_candidate(_candidates(data), callback_data.key)
        if chosen is None:
            await nav.refresh(notice=COPY.t(ctx.lang, "city.stale"))
            return
        location = await deps.household.set_location(actor, chosen)
        await state.clear()
        await nav.back(notice=COPY.t(ctx.lang, "city.set", place=place_name(chosen)))
        logger.info("city set", extra={"location_id": int(location.id)})

    @router.callback_query(CityClear.filter())
    async def on_clear(
        query: CallbackQuery, nav: Navigator, actor: Actor, deps: BotDeps, ctx: ScreenContext
    ) -> None:
        await deps.household.clear_location(actor)
        await nav.refresh(notice=COPY.t(ctx.lang, "city.cleared"))

    ext.routers.add(router)
    for factory in (CityEnter, CityConfirm, CityClear):
        ext.callbacks.add(factory)
    ext.screens.add(CityPickScreen(container))
