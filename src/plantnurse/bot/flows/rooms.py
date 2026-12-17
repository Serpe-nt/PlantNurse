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

from plantnurse.bot.flows.copy import COPY
from plantnurse.bot.flows.setup_common import (
    SetupFlow,
    StaleSetupGuard,
    cancel_button,
    read_flow,
    require_admin,
)
from plantnurse.bot.ui.copy import line as copy_line
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain import limits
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
from plantnurse.domain.enums import Compass8, Language, ObstructionPreset, Railing, WindowSizePreset
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.presets import COMPASS8_AZIMUTH

logger = logging.getLogger(__name__)

GEOMETRY_LINE: Final = COPY.t(
    Language.en, "room.geometry"
)  # English; the screen draws it per reader
COMPASS_HELP: Final = COPY.t(Language.en, "room.compass_help")
NAME_CODES: Final = ("living", "bedroom", "kitchen", "bath", "office", "balcony")
NAME_PRESETS: Final = {c: COPY.t(Language.en, f"room.preset.{c}") for c in NAME_CODES}  # English
# Rows of the compass keyboard: the view from above, north at the top.
COMPASS_ROWS: Final = (
    (Compass8.nw, Compass8.n, Compass8.ne),
    (Compass8.w, Compass8.e),
    (Compass8.sw, Compass8.s, Compass8.se),
)
WINDOW_WORD: Final = {w: COPY.t(Language.en, f"room.window.{w.value}") for w in WindowSizePreset}
OBSTRUCTION_WORD: Final = {
    o: COPY.t(Language.en, f"room.obstruction.{o.value}") for o in ObstructionPreset
}
RAILING_WORD: Final = {
    r: COPY.t(Language.en, f"room.railing.{r.value}")
    for r in (Railing.solid, Railing.glass, Railing.open)
}  # English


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


def compass_label(c: Compass8, lang: Language = Language.en) -> str:
    return f"{COPY.t(lang, f'compass.{c.value}')} · {int(COMPASS8_AZIMUTH[c])}°"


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


def question_view(draft: dict[str, Any], typing: bool, lang: Language = Language.en) -> View:
    summary = []
    if "name" in draft:
        summary.append(f"<b>{esc(draft['name'])}</b>")
    if "kind" in draft:
        summary.append(
            COPY.t(lang, "room.outdoor" if draft["kind"] == "outdoor" else "room.indoor")
        )
    if "facing" in draft:
        summary.append(
            COPY.t(lang, "room.facing_summary", dir=COPY.t(lang, f"compass.{draft['facing']}"))
        )
    top = COPY.t(lang, "room.head") + ("\n" + " · ".join(summary) if summary else "")
    foot = f"\n\n{COPY.t(lang, 'room.geometry')}"
    cancel = (cancel_button(lang),)
    question = next_question(draft)
    if typing or question is Question.name:
        if typing:
            text = COPY.t(lang, "room.type", top=top, foot=foot)
            return View(text=text, rows=(cancel,), back=False)
        presets = [
            _pick(Question.name, code, COPY.t(lang, f"room.preset.{code}")) for code in NAME_CODES
        ]
        pairs = [tuple(presets[i : i + 2]) for i in range(0, len(presets), 2)]
        typed = Button(label=COPY.t(lang, "room.type_other"), callback_data=RoomNameType().pack())
        return View(
            text=COPY.t(lang, "room.ask_name", top=top, foot=foot),
            rows=(*pairs, (typed,), cancel),
            back=False,
        )
    if question is Question.kind:
        where = (
            (_pick(Question.kind, "indoor", COPY.t(lang, "room.kind.indoor")),),
            (_pick(Question.kind, "outdoor", COPY.t(lang, "room.kind.outdoor")),),
            cancel,
        )
        return View(text=COPY.t(lang, "room.ask_kind", top=top, foot=foot), rows=where, back=False)
    if question is Question.facing:
        compass = tuple(
            tuple(_pick(Question.facing, c.value, compass_label(c, lang)) for c in row)
            for row in COMPASS_ROWS
        )
        text = COPY.t(
            lang, "room.ask_facing", top=top, foot=foot, help=COPY.t(lang, "room.compass_help")
        )
        return View(text=text, rows=(*compass, cancel), back=False)
    if question is Question.window:
        buttons = tuple(
            _pick(Question.window, w.value, COPY.t(lang, f"room.window.{w.value}"))
            for w in WindowSizePreset
        )
        return View(
            text=COPY.t(lang, "room.ask_window", top=top, foot=foot),
            rows=(buttons[:2], buttons[2:], cancel),
            back=False,
        )
    if question is Question.obstruction:
        outside = tuple(
            (_pick(Question.obstruction, o.value, COPY.t(lang, f"room.obstruction.{o.value}")),)
            for o in ObstructionPreset
        )
        return View(
            text=COPY.t(lang, "room.ask_outside", top=top, foot=foot),
            rows=(*outside, cancel),
            back=False,
        )
    if question is Question.slab:
        above = (
            (_pick(Question.slab, "yes", COPY.t(lang, "room.slab.yes")),),
            (_pick(Question.slab, "no", COPY.t(lang, "room.slab.no")),),
            cancel,
        )
        return View(text=COPY.t(lang, "room.ask_slab", top=top, foot=foot), rows=above, back=False)
    buttons = tuple(
        _pick(Question.railing, r.value, COPY.t(lang, f"room.railing.{r.value}"))
        for r in RAILING_WORD
    )
    return View(
        text=COPY.t(lang, "room.ask_railing", top=top, foot=foot),
        rows=(buttons, cancel),
        back=False,
    )


class RoomSetupScreen(Screen[NoParams]):
    name = "room_setup"
    code = "fr"
    params_model = NoParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        state, data = await read_flow(self._c, ctx.chat_id)
        return question_view(
            dict(data.get("room", {})), state == SetupFlow.room_name.state, ctx.lang
        )


def apply_answer(
    draft: dict[str, Any], field: Question, value: str, lang: Language = Language.en
) -> None:
    """Check a button's value and put it in the draft; ValueError when it is not one of the choices."""
    if field is Question.name:
        if value not in NAME_PRESETS:
            raise KeyError(value)
        draft["name"] = COPY.t(
            lang, f"room.preset.{value}"
        )  # a preset name, in the asker's language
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
    "empty": COPY.t(Language.en, "room.name_empty"),
    "too_long": COPY.t(Language.en, "room.name_too_long"),
}  # English; finish() words them per reader


def register(ext: BotExtensions) -> None:
    router = Router(name="flows_rooms")
    router.message.outer_middleware(StaleSetupGuard())
    container = ext.container

    async def finish(
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        draft: dict[str, Any],
        lang: Language,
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
                problem = {"empty": "room.name_empty", "too_long": "room.name_too_long"}
                await nav.refresh(notice=COPY.t(lang, problem.get(exc.reason, "room.name_bad")))
                return
            raise
        await state.clear()
        await nav.back(notice=COPY.t(lang, "room.ready", room=room.name))
        logger.info("room created", extra={"room_id": int(room.id)})

    async def answered(
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        draft: dict[str, Any],
        lang: Language,
    ) -> None:
        if next_question(draft) is None:
            await finish(state, nav, actor, deps, draft, lang)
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
        ctx: ScreenContext,
    ) -> None:
        current = await nav.current()
        if current is None or current.name != "room_setup":  # a button of a finished or left wizard
            await nav.refresh(notice=copy_line(ctx.lang, "stale_button"))
            return
        draft = dict((await state.get_data()).get("room", {}))
        try:
            apply_answer(draft, callback_data.question, callback_data.value, ctx.lang)
        except (ValueError, KeyError):
            await nav.refresh(notice=copy_line(ctx.lang, "stale_button"))
            return
        await answered(state, nav, actor, deps, draft, ctx.lang)

    @router.callback_query(RoomNameType.filter())
    async def on_type(
        query: CallbackQuery, state: FSMContext, nav: Navigator, actor: Actor
    ) -> None:
        require_admin(actor, "room_setup")  # before any flow state is set
        await state.set_state(SetupFlow.room_name)
        await nav.refresh()

    @router.message(SetupFlow.room_name, F.text)
    async def on_name(
        message: Message,
        state: FSMContext,
        nav: Navigator,
        actor: Actor,
        deps: BotDeps,
        ctx: ScreenContext,
    ) -> None:
        name = (message.text or "").strip()
        if (
            not name or len(name) > limits.ROOM_NAME
        ):  # asked again here, before the draft or state change
            problem = "room.name_empty" if not name else "room.name_too_long"
            await nav.refresh(notice=COPY.t(ctx.lang, problem))
            return
        draft = dict((await state.get_data()).get("room", {}))
        draft["name"] = name
        await state.set_state(None)
        await answered(state, nav, actor, deps, draft, ctx.lang)

    ext.routers.add(router)
    for factory in (RoomPick, RoomNameType):
        ext.callbacks.add(factory)
    ext.screens.add(RoomSetupScreen(container))
