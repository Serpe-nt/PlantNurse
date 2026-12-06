"""The city flow, shared by onboarding and Settings: type a name, pick a candidate, confirm."""

from __future__ import annotations

import logging
from typing import Annotated, Any, Final

from aiogram import F, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from pydantic import Field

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
from plantnurse.domain.errors import NotAvailable, ValidationFailed
from plantnurse.domain.light_weather import GeocodeCandidate

logger = logging.getLogger(__name__)

NOT_FOUND_NOTICE: Final = "I could not find that place. Try the city name on its own."
BAD_TEXT_NOTICE: Final = "Send a city name, up to 100 characters."
DOWN_NOTICE: Final = (
    "City search is not available right now. Try again in a minute, or skip for now."
)
CITY_LINE: Final = "I use your city for the weather and the sun. Nothing else is sent."


class CityPickParams(ScreenParams):
    key: Annotated[str, Field(max_length=16)] = ""  # a candidate's key; empty shows the list


class CityEnter(CallbackData, prefix="fce"):
    """Start (or restart) the search: wait for the city name as text."""


class CityConfirm(CallbackData, prefix="fcy"):
    key: Annotated[str, Field(max_length=16)]


class CityClear(CallbackData, prefix="fcz"):
    """Use no city: light and weather then say they are not available."""


def candidate_key(c: GeocodeCandidate) -> str:
    """A stable identifier of a candidate: its coordinates in hundredths of a degree."""
    return f"{round(c.latitude * 100)}_{round(c.longitude * 100)}"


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
        head = "📍 <b>Your city</b>"
        if state == SetupFlow.city_text.state:
            text = f"{head}\nType the name of your city and send it.\n{CITY_LINE}"
            return View(text=text, rows=((cancel_button(),),), back=False)
        chosen = next((c for c in cands if candidate_key(c) == params.key), None)
        if chosen is not None:
            text = f"{head}\nUse <b>{esc(place_name(chosen))}</b>?\n{CITY_LINE}"
            rows = (
                (
                    Button(
                        label="✅ Yes, use it",
                        intent=ButtonIntent.main,
                        callback_data=CityConfirm(key=params.key).pack(),
                    ),
                ),
                (screen_button(reg, "↩ Pick another", "city_pick"),),
                (cancel_button(),),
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
            text = f"{head}\nWhich one is yours?"
            again = Button(label="🔎 Search again", callback_data=CityEnter().pack())
            return View(text=text, rows=(*choices, (again,), (cancel_button(),)), back=False)
        text = f"{head}\nTap Search and type your city's name.\n{CITY_LINE}"
        search = Button(
            label="🔎 Search", intent=ButtonIntent.main, callback_data=CityEnter().pack()
        )
        return View(text=text, rows=((search,), (cancel_button(),)), back=False)


async def search(deps: BotDeps, text: str) -> tuple[list[GeocodeCandidate], str | None]:
    """Up to five candidates for the typed text, or a notice saying why there are none."""
    try:
        found = await deps.weather.search(text)
    except ValidationFailed:
        return [], BAD_TEXT_NOTICE
    except NotAvailable:
        return [], DOWN_NOTICE
    return list(found), None if found else NOT_FOUND_NOTICE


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
    async def on_text(message: Message, state: FSMContext, nav: Navigator, deps: BotDeps) -> None:
        found, notice = await search(deps, message.text or "")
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
    ) -> None:
        require_admin(actor, "city_confirm")
        data = await state.get_data()
        chosen = next((c for c in _candidates(data) if candidate_key(c) == callback_data.key), None)
        if chosen is None:
            await nav.refresh(notice="That choice is out of date. Search again.")
            return
        location = await deps.household.set_location(actor, chosen)
        await state.clear()
        await nav.back(notice=f"City set to {place_name(chosen)}.")
        logger.info("city set", extra={"location_id": int(location.id)})

    @router.callback_query(CityClear.filter())
    async def on_clear(query: CallbackQuery, nav: Navigator, actor: Actor, deps: BotDeps) -> None:
        await deps.household.clear_location(actor)
        await nav.refresh(notice="No city set. Light and weather will say they are not available.")

    ext.routers.add(router)
    for factory in (CityEnter, CityConfirm, CityClear):
        ext.callbacks.add(factory)
    ext.screens.add(CityPickScreen(container))
