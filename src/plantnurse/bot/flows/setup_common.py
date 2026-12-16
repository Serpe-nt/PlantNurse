"""Shared pieces of the setup flows: flow states, the Cancel button and reads of the flow storage.

Flow state and data live in fsm_state under aiogram's own destiny (default). The admin's onboarding
progress is a record of the same table under a destiny of its own, so a plain /start, which clears the
default destiny, does not lose it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, Final

from aiogram import BaseMiddleware, Router
from aiogram.filters.callback_data import CallbackData
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, TelegramObject

from plantnurse.bot.container import BotRuntime
from plantnurse.bot.ui.copy import COPY
from plantnurse.bot.ui.nav import Navigator
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import Button, ButtonIntent
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import PermissionDenied

DEFAULT_DESTINY: Final = "default"  # aiogram's flow state and data
ONBOARDING_DESTINY: Final = "onboarding"  # the admin's onboarding progress


class SetupFlow(StatesGroup):
    """The steps that wait for typed text; every other answer is a button."""

    city_text = State()
    room_name = State()
    time_text = State()


# The one screen each typed-text state belongs to: a state whose live screen is elsewhere is stale.
STATE_SCREENS: Final[dict[str, str]] = {
    SetupFlow.city_text.state or "": "city_pick",  # onboarding opens the same screen
    SetupFlow.room_name.state or "": "room_setup",
    SetupFlow.time_text.state or "": "settings_time",
}


class StaleSetupGuard(BaseMiddleware):
    """Forget a typed-text state whose screen the member has left (outer middleware of a flow router).

    Home, Today and Back do not clear flow state; without this, the next message would be taken by
    the flow the member walked away from (the city text would go to the geocoder).
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        screen = STATE_SCREENS.get(str(data.get("raw_state")))
        nav: Navigator | None = data.get("nav")
        state: FSMContext | None = data.get("state")
        if screen is not None and nav is not None and state is not None:
            current = await nav.current()
            if current is None or current.name != screen:
                await state.set_state(None)
                data["raw_state"] = None
        return await handler(event, data)


class FlowCancel(CallbackData, prefix="fcx"):
    """Cancel: clear the flow state and go back to the screen the flow started from."""


def cancel_button(lang: Language = Language.en) -> Button:
    return Button(
        label=COPY.t(lang, "nav.cancel"),
        intent=ButtonIntent.neutral,
        callback_data=FlowCancel().pack(),
    )


def require_admin(actor: Actor, operation: str) -> None:
    """For handlers that write only to the bot's own storage; services guard everything else."""
    if not actor.is_admin:
        raise PermissionDenied(operation, actor.kind)


async def read_flow(container: Container, chat_id: int) -> tuple[str | None, dict[str, Any]]:
    """The chat's flow state name and data, as the handlers last left them."""
    storage = container.get(BotRuntime).storage
    key = storage.key(chat_id, DEFAULT_DESTINY)
    return await storage.get_state(key), await storage.get_data(key)


async def read_progress(container: Container, chat_id: int) -> dict[str, Any]:
    return await container.get(BotRuntime).storage.read_record(chat_id, ONBOARDING_DESTINY) or {}


async def write_progress(container: Container, chat_id: int, data: dict[str, Any]) -> None:
    await container.get(BotRuntime).storage.write_record(chat_id, ONBOARDING_DESTINY, data)


def register_cancel(router: Router) -> None:
    @router.callback_query(FlowCancel.filter())
    async def on_cancel(query: CallbackQuery, state: FSMContext, nav: Navigator) -> None:
        await state.clear()
        await nav.back()
