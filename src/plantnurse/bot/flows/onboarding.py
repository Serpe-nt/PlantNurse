"""Onboarding (admin, resumable): welcome, city, first room, first plant, invite the household.

Each step is derived from what the household already has (Household.setup_status) plus the admin's own
progress record (welcomed, skipped steps, done), so leaving and coming back, a restart or a plain /start
all continue at the first step still open.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Final

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery

from plantnurse.bot.flows.members import InviteNew
from plantnurse.bot.flows.setup_city import CityEnter
from plantnurse.bot.flows.setup_common import (
    cancel_button,
    read_progress,
    require_admin,
    write_progress,
)
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    ChecklistEntry,
    NoParams,
    Screen,
    ScreenContext,
    ScreenRef,
    View,
)

STEP_COUNT: Final = 4  # city, room, plant, members


class Step(StrEnum):
    welcome = "welcome"
    city = "city"
    room = "room"
    plant = "plant"
    members = "members"


class OnbStep(CallbackData, prefix="fob"):
    """Pass a step: Let's start, Skip for now, Next or Finish."""

    step: Step


def _pass(label: str, step: Step, *, main: bool = False) -> Button:
    return Button(
        label=label,
        intent=ButtonIntent.main if main else ButtonIntent.neutral,
        callback_data=OnbStep(step=step).pack(),
    )


async def pending_step(container: Container, deps: BotDeps, chat_id: int) -> Step | None:
    """The first step still open, or None when onboarding is finished."""
    progress = await read_progress(container, chat_id)
    status = await deps.household.setup_status()
    skipped = set(progress.get("skipped", ()))
    if not progress.get("welcomed"):
        return Step.welcome
    if not status.has_location and Step.city not in skipped:
        return Step.city
    if not status.has_room and Step.room not in skipped:
        return Step.room
    if not status.has_plant and Step.plant not in skipped:
        return Step.plant
    return None if progress.get("done") else Step.members


class OnboardingScreen(Screen[NoParams]):
    name = "onboarding"
    code = "fo"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)
        step = await pending_step(self._c, ctx.deps, ctx.chat_id)
        head = "🌿 <b>Let's set up PlantNurse</b>"
        leave = (cancel_button(),)
        if step is None:
            return View(text=f"{head}\nEverything is set up. 🎉", rows=(), back=False)
        if step is Step.welcome:
            text = (
                f"{head}\nHi! I'm your household's plant nurse. I keep each plant's care on track "
                f"and write only when something needs doing.\n\n"
                f"Four quick steps: your city, a first room, a first plant, and who else helps. "
                f"You can stop at any step and pick up again later."
            )
            return View(
                text=text, rows=((_pass("Let's start", step, main=True),), leave), back=False
            )
        count = {Step.city: 1, Step.room: 2, Step.plant: 3, Step.members: 4}[step]
        head = f"{head}\nStep {count} of {STEP_COUNT}"
        if step is Step.city:
            text = (
                f"{head} · City\nWhich city are you in? I use it for the weather and for how much "
                f"sun your windows get. Skip it and everything else still works; light and weather "
                f"will say they are not available."
            )
            search = Button(
                label="📍 Enter my city",
                intent=ButtonIntent.main,
                callback_data=CityEnter().pack(),
            )
            return View(
                text=text, rows=((search,), (_pass("Skip for now", step),), leave), back=False
            )
        if step is Step.room:
            text = (
                f"{head} · First room\nWhere do your plants live? A few taps tell me the window, "
                f"so I can judge the light."
            )
            add = screen_button(reg, "🏠 Add a room", "room_setup", intent=ButtonIntent.main)
            return View(text=text, rows=((add,), (_pass("Skip for now", step),), leave), back=False)
        if step is Step.plant:
            if reg.screen("add_plant") is None:
                text = f"{head} · First plant\nAdd plants from Home."
                return View(text=text, rows=((_pass("Next", step, main=True),), leave), back=False)
            text = f"{head} · First plant\nSend me a photo or a name and I will do the rest."
            add = screen_button(reg, "🌱 Add my first plant", "add_plant", intent=ButtonIntent.main)
            return View(text=text, rows=((add,), (_pass("Skip for now", step),), leave), back=False)
        text = (
            f"{head} · Household\nWho else looks after the plants? Each person gets an invite link "
            f"that works once. Everyone chooses their own nudges."
        )
        invite = Button(label="🔗 Invite someone", callback_data=InviteNew().pack())
        return View(
            text=text, rows=((invite,), (_pass("Finish", step, main=True),), leave), back=False
        )


async def start_screen(container: Container, ctx: ScreenContext) -> ScreenRef | None:
    """Plain /start: onboarding for the admin while setup is missing, otherwise Home."""
    if not ctx.actor.is_admin:
        return None
    progress = await read_progress(container, ctx.chat_id)
    if progress.get("done"):
        return None
    status = await ctx.deps.household.setup_status()
    if status.has_location and status.has_room and status.has_plant:
        return None
    return ScreenRef(name="onboarding")


async def checklist_lines(container: Container, ctx: ScreenContext) -> tuple[str, ...]:
    """Home: what setup still lacks (admin only)."""
    if not ctx.actor.is_admin:
        return ()
    status = await ctx.deps.household.setup_status()
    progress = await read_progress(container, ctx.chat_id)
    missing = []
    if not status.has_location:
        missing.append("your city (in Settings)")
    if not status.has_room:
        missing.append("a room (in Rooms)")
    if not status.has_plant:
        missing.append("a first plant (Add plant)")
    alone = status.member_count == 1 and status.pending_invites == 0
    if alone and not progress.get("done"):
        missing.append("household members (in Settings)")
    if not missing:
        return ()
    guide = "" if progress.get("done") else " Send /start for the guided setup."
    return (f"🧭 Still to set up: {', '.join(missing)}.{guide}",)


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_onboarding")
    container = ext.container

    @router.callback_query(OnbStep.filter())
    async def on_step(
        query: CallbackQuery,
        callback_data: OnbStep,
        nav: Navigator,
        actor: Actor,
        ctx: ScreenContext,
    ) -> None:
        require_admin(actor, "onboarding")
        progress: dict[str, Any] = await read_progress(container, ctx.chat_id)
        step = callback_data.step
        if step is Step.welcome:
            progress["welcomed"] = True
        elif step is Step.members:
            progress["done"] = True
        else:
            progress["skipped"] = sorted({*progress.get("skipped", ()), step.value})
        await write_progress(container, ctx.chat_id, progress)
        if step is Step.members:
            await nav.home(notice="Setup finished. 🌿")
        else:
            await nav.refresh()

    async def resolve(ctx: ScreenContext) -> ScreenRef | None:
        return await start_screen(container, ctx)

    async def lines(ctx: ScreenContext) -> tuple[str, ...]:
        return await checklist_lines(container, ctx)

    ext.routers.add(router)
    ext.callbacks.add(OnbStep)
    ext.screens.add(OnboardingScreen(container))
    ext.home_checklist.add(ChecklistEntry(key="setup", order=10, lines=lines))
    ext.start_screen.set(resolve)
