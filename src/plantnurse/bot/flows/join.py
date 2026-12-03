"""Joining by invite link (/start inv_<code>) and the three-screen welcome tour."""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Final

from aiogram.types import Message

from plantnurse.bot.flows.members import INVITE_PREFIX
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    ButtonIntent,
    Screen,
    ScreenContext,
    ScreenParams,
    StartPayloadEntry,
    View,
)
from plantnurse.domain.enums import ActorKind
from plantnurse.domain.errors import Refused

logger = logging.getLogger(__name__)

REFUSAL: Final = "That invite link does not work any more. Ask the household admin for a new one."


class TourStep(StrEnum):
    what = "what"
    care = "care"
    nudges = "nudges"


class TourParams(ScreenParams):
    step: TourStep = TourStep.what


class WelcomeTourScreen(Screen[TourParams]):
    name = "welcome_tour"
    code = "fw"
    params_model = TourParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: TourParams) -> View:
        reg = registry_of(self._c)
        head = "👋 <b>Welcome to PlantNurse</b>"
        if params.step is TourStep.what:
            text = (
                f"{head}\n1 of 3\n"
                "I help your household keep its plants alive. I know each plant's room, its light "
                "and its care history, and I tell you what needs doing today."
            )
            nxt = screen_button(
                reg,
                "Next →",
                "welcome_tour",
                TourParams(step=TourStep.care),
                intent=ButtonIntent.main,
            )
            return View(text=text, rows=((nxt,),), back=False)
        if params.step is TourStep.care:
            text = (
                f"{head}\n2 of 3\n"
                "Care messages list what is due. Tap an item to log it, or tell me what you "
                "saw. If someone else already did it, you will see who and when, and you can "
                "still say you did it too."
            )
            nxt = screen_button(
                reg,
                "Next →",
                "welcome_tour",
                TourParams(step=TourStep.nudges),
                intent=ButtonIntent.main,
            )
            return View(text=text, rows=((nxt,),), back=False)
        text = (
            f"{head}\n3 of 3\n"
            "I write only when something needs doing. In My nudges you choose whether you get "
            "care messages, and whether urgent alerts such as frost reach you."
        )
        rows = (
            (screen_button(reg, "🔔 Open My nudges", "my_nudges"),),
            (screen_button(reg, "✅ Go to Home", "home", intent=ButtonIntent.main),),
        )
        return View(text=text, rows=rows, back=False)


def register(ext: BotExtensions) -> None:
    async def on_invite(
        message: Message,
        *,
        start_arg: str,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        user = message.from_user
        if user is None:
            return
        if actor.kind is not ActorKind.none:
            await nav.open("home")  # a current member who opens a link lands on Home
            return
        name = (user.full_name or "New member")[: limits.MEMBER_DISPLAY_NAME]
        try:
            member = await deps.users.redeem_invite(start_arg, user.id, name)
        except Refused as exc:  # used, expired, revoked, unknown: one refusal, nothing stored
            logger.info("invite refused", extra={"code": exc.code})
            await out.send(message.chat.id, View(text=REFUSAL), persist=False)
            return
        await out.member_seen(message.chat.id)
        await nav.with_actor(await deps.users.resolve(user.id)).open("welcome_tour")
        admin = await deps.users.admin()
        notice = View(text=f"👋 <b>{esc(member.display_name)}</b> joined as a helper.")
        await out.send(admin.telegram_user_id, notice)

    ext.screens.add(WelcomeTourScreen(ext.container))
    ext.start_payload.add(StartPayloadEntry(prefix=INVITE_PREFIX, handler=on_invite))
