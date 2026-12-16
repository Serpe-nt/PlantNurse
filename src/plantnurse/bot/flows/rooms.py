"""Quick room setup (admin): a name, indoor or outdoor, then only the questions that room needs.

Indoor: direction, window size, obstruction. Balcony or outdoor: direction, slab above, railing. Answers
are kept in the flow data until the last one arrives; Inventory then saves the room in one call.
"""

from __future__ import annotations

import logging
from enum import StrEnum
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
from plantnurse.bot.ui.constants import STALE_BUTTON_LINE
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    NoParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import Compass8, ObstructionPreset, Railing, WindowSizePreset
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.presets import COMPASS8_AZIMUTH

logger = logging.getLogger(__name__)

GEOMETRY_LINE: Final = "Exact sizes and positions are edited in the Mini App."
COMPASS_HELP: Final = "Stand facing out of the window.\nRead the direction on your phone's compass."
NAME_PRESETS: Final = {
    "living": "Living room",
    "bedroom": "Bedroom",
    "kitchen": "Kitchen",
    "bath": "Bathroom",
    "office": "Office",
    "balcony": "Balcony",
}
# Rows of the compass keyboard: the view from above, north at the top.
COMPASS_ROWS: Final = (
    (Compass8.nw, Compass8.n, Compass8.ne),
    (Compass8.w, Compass8.e),
    (Compass8.sw, Compass8.s, Compass8.se),
)
WINDOW_WORD: Final = {
    WindowSizePreset.small: "Small",
    WindowSizePreset.medium: "Medium",
    WindowSizePreset.large: "Large",
    WindowSizePreset.balcony_door: "Balcony door",
}
OBSTRUCTION_WORD: Final = {
    ObstructionPreset.open_sky: "Open sky",
    ObstructionPreset.partly_blocked: "Partly blocked",
    ObstructionPreset.heavily_blocked: "Heavily blocked",
}
RAILING_WORD: Final = {Railing.solid: "Solid", Railing.glass: "Glass", Railing.open: "Open"}


class Question(StrEnum):
    name = "name"
    kind = "kind"
    facing = "facing"
    window = "window"
    obstruction = "obstruction"
    slab = "slab"
    railing = "railing"


class RoomPick(CallbackData, prefix="frp"):
    """One answer of the room questions: the question and the chosen value's code."""

    question: Question
    value: Annotated[str, Field(max_length=16)]


class RoomNameType(CallbackData, prefix="frt"):
    """Wait for the room's name as text."""


def compass_label(c: Compass8) -> str:
    return f"{c.value.upper()} · {int(COMPASS8_AZIMUTH[c])}°"


def next_question(draft: dict[str, Any]) -> Question | None:
    """The first question without an answer; None when the room is complete."""
    outdoor = draft.get("kind") == "outdoor"
    order = (
        (Question.name, Question.kind, Question.facing, Question.slab, Question.railing)
        if outdoor
        else (Question.name, Question.kind, Question.facing, Question.window, Question.obstruction)
    )
    if Question.kind.value not in draft:
        return Question.name if "name" not in draft else Question.kind
    return next((f for f in order if f.value not in draft), None)


def _pick(field: Question, value: str, label: str) -> Button:
    return Button(label=label, callback_data=RoomPick(question=field, value=value).pack())


def question_view(draft: dict[str, Any], typing: bool) -> View:
    head = "🏠 <b>New room</b>"
    summary = []
    if "name" in draft:
        summary.append(f"<b>{esc(draft['name'])}</b>")
    if "kind" in draft:
        summary.append("balcony or outdoor spot" if draft["kind"] == "outdoor" else "indoor")
    if "facing" in draft:
        summary.append(f"facing {Compass8(draft['facing']).value.upper()}")
    top = head + ("\n" + " · ".join(summary) if summary else "")
    foot = f"\n\n{GEOMETRY_LINE}"
    cancel = (cancel_button(),)
    question = next_question(draft)
    if typing or question is Question.name:
        if typing:
            text = f"{top}\nType the room's name and send it.{foot}"
            return View(text=text, rows=(cancel,), back=False)
        presets = [_pick(Question.name, code, name) for code, name in NAME_PRESETS.items()]
        pairs = [tuple(presets[i : i + 2]) for i in range(0, len(presets), 2)]
        typed = Button(label="✏️ Type another name", callback_data=RoomNameType().pack())
        return View(
            text=f"{top}\nWhat is the room called?{foot}",
            rows=(*pairs, (typed,), cancel),
            back=False,
        )
    if question is Question.kind:
        where = (
            (_pick(Question.kind, "indoor", "🛋 Indoor room"),),
            (_pick(Question.kind, "outdoor", "🌤 Balcony or outdoor spot"),),
            cancel,
        )
        return View(text=f"{top}\nWhere is it?{foot}", rows=where, back=False)
    if question is Question.facing:
        compass = tuple(
            tuple(_pick(Question.facing, c.value, compass_label(c)) for c in row)
            for row in COMPASS_ROWS
        )
        text = f"{top}\nWhich way does it face?\n{COMPASS_HELP}{foot}"
        return View(text=text, rows=(*compass, cancel), back=False)
    if question is Question.window:
        buttons = tuple(_pick(Question.window, w.value, WINDOW_WORD[w]) for w in WindowSizePreset)
        return View(
            text=f"{top}\nHow big is the window?{foot}",
            rows=(buttons[:2], buttons[2:], cancel),
            back=False,
        )
    if question is Question.obstruction:
        outside = tuple(
            (_pick(Question.obstruction, o.value, OBSTRUCTION_WORD[o]),) for o in ObstructionPreset
        )
        return View(
            text=f"{top}\nWhat is outside the window?{foot}", rows=(*outside, cancel), back=False
        )
    if question is Question.slab:
        above = (
            (_pick(Question.slab, "yes", "Yes, something is above"),),
            (_pick(Question.slab, "no", "No, open above"),),
            cancel,
        )
        return View(text=f"{top}\nIs there a slab or balcony above?{foot}", rows=above, back=False)
    buttons = tuple(_pick(Question.railing, r.value, RAILING_WORD[r]) for r in RAILING_WORD)
    return View(text=f"{top}\nWhat is the railing like?{foot}", rows=(buttons, cancel), back=False)


class RoomSetupScreen(Screen[NoParams]):
    name = "room_setup"
    code = "fr"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        state, data = await read_flow(self._c, ctx.chat_id)
        return question_view(dict(data.get("room", {})), state == SetupFlow.room_name.state)


def apply_answer(draft: dict[str, Any], field: Question, value: str) -> None:
    """Check a button's value and put it in the draft; ValueError when it is not one of the choices."""
    if field is Question.name:
        draft["name"] = NAME_PRESETS[value]
    elif field is Question.kind:
        if value not in ("indoor", "outdoor"):
            raise ValueError(value)
        draft["kind"] = value
    elif field is Question.facing:
        draft["facing"] = Compass8(value).value
    elif field is Question.window:
        draft["window"] = WindowSizePreset(value).value
    elif field is Question.obstruction:
        draft["obstruction"] = ObstructionPreset(value).value
    elif field is Question.slab:
        if value not in ("yes", "no"):
            raise ValueError(value)
        draft["slab"] = value == "yes"
    else:
        draft["railing"] = Railing(value).value


NAME_PROBLEM: Final = {
    "empty": "A room needs a name.",
    "too_long": "That name is too long. Use up to 40 characters.",
}


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_rooms")
    router.message.outer_middleware(StaleSetupGuard())
    container = ext.container

    async def finish(
        state: FSMContext, nav: Navigator, actor: Actor, deps: BotDeps, draft: dict[str, Any]
    ) -> None:
        """Save the complete draft through Inventory and go back to where the flow started."""
        name = str(draft["name"])
        facing = Compass8(draft["facing"])
        try:
            if draft["kind"] == "outdoor":
                room = await deps.inventory.quick_outdoor(
                    actor, name, facing, bool(draft["slab"]), Railing(draft["railing"])
                )
            else:
                room = await deps.inventory.quick_room(
                    actor,
                    name,
                    facing,
                    window=WindowSizePreset(draft["window"]),
                    obstruction=ObstructionPreset(draft["obstruction"]),
                )
        except ValidationFailed as exc:
            if exc.field == "name":  # only the name is asked again; the rest is kept
                draft.pop("name", None)
                await state.update_data(room=draft)
                await state.set_state(SetupFlow.room_name)  # the next text is the new name
                await nav.refresh(notice=NAME_PROBLEM.get(exc.reason, "I can't use that name."))
                return
            raise
        await state.clear()
        await nav.back(notice=f"{room.name} is ready. Fine-tune it in the Mini App.")
        logger.info("room created", extra={"room_id": int(room.id)})

    async def answered(
        state: FSMContext, nav: Navigator, actor: Actor, deps: BotDeps, draft: dict[str, Any]
    ) -> None:
        if next_question(draft) is None:
            await finish(state, nav, actor, deps, draft)
            return
        await state.update_data(room=draft)
        await nav.refresh()

    @router.callback_query(RoomPick.filter())
    async def on_pick(
        query: CallbackQuery,
        callback_data: RoomPick,
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
    ) -> None:
        draft = dict((await state.get_data()).get("room", {}))
        try:
            apply_answer(draft, callback_data.question, callback_data.value)
        except (ValueError, KeyError):
            await nav.refresh(notice=STALE_BUTTON_LINE)
            return
        await answered(state, nav, actor, deps, draft)

    @router.callback_query(RoomNameType.filter())
    async def on_type(
        query: CallbackQuery, state: FSMContext, nav: Navigator, actor: Actor
    ) -> None:
        require_admin(actor, "room_setup")  # before any flow state is set
        await state.set_state(SetupFlow.room_name)
        await nav.refresh()

    @router.message(SetupFlow.room_name, F.text)
    async def on_name(
        message: Message, state: FSMContext, nav: Navigator, actor: Actor, deps: BotDeps
    ) -> None:
        name = (message.text or "").strip()
        draft = dict((await state.get_data()).get("room", {}))
        draft["name"] = name
        await state.set_state(None)
        await answered(state, nav, actor, deps, draft)

    ext.routers.add(router)
    for factory in (RoomPick, RoomNameType):
        ext.callbacks.add(factory)
    ext.screens.add(RoomSetupScreen(container))
