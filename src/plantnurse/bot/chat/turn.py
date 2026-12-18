"""One chat turn: working state, drafts, the final answer in parts, refusals and outages.

Prompt assembly, the guard check and sessions are the Chat protocol's; this is the Telegram side of it.
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from aiogram.exceptions import TelegramAPIError
from aiogram.methods import SendMessageDraft

from plantnurse.ai.html import sanitise
from plantnurse.bot.chat.callbacks import SaveCb
from plantnurse.bot.chat.constants import DRAFT_INTERVAL_S, DRAFT_SHOW_UNITS
from plantnurse.bot.chat.copy import COPY
from plantnurse.bot.chat.htmlsplit import clip_html, close_html, split_html
from plantnurse.bot.chat.suggestions import send_suggestions
from plantnurse.bot.ui.copy import line
from plantnurse.bot.ui.out import SendResult, SendState, TelegramOut
from plantnurse.bot.ui.text import MESSAGE_LIMIT, esc, rendered_length
from plantnurse.bot.ui.working import working
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    ChatTurnRequest,
    FallbackNotice,
    TextDelta,
    TurnFinal,
    TurnRefused,
    TurnUnavailable,
)
from plantnurse.domain.bot_framework import BotDeps, Button, View
from plantnurse.domain.enums import Language
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId

logger = logging.getLogger(__name__)
ELLIPSIS = "…"
_draft_ids = itertools.count(1)  # one non-zero draft ID per answer, never reused in a process


@dataclass(frozen=True)
class TurnTarget:
    """What a turn is about: a plant (name for the 'About the ...' line when it differs), or nothing."""

    plant_id: PlantId | None
    name_line: str | None = None


def about_line(nickname: str, lang: Language) -> str:
    return COPY.t(lang, "line.about", name=esc(nickname))


class _Drafts:
    """sendMessageDraft for one answer: leading edge, at most one per DRAFT_INTERVAL_S."""

    def __init__(self, out: TelegramOut, chat_id: int, enabled: bool) -> None:
        self._out, self._chat_id, self._on = out, chat_id, enabled
        self._id = next(_draft_ids)
        self._last: datetime | None = None

    async def show(self, text: str) -> None:
        now = self._out.clock.now()
        if not self._on or (
            self._last is not None and now - self._last < timedelta(seconds=DRAFT_INTERVAL_S)
        ):
            return
        self._last = now
        shown = close_html(sanitise(text))  # the whole text each time: a tag may span deltas
        if rendered_length(shown) > MESSAGE_LIMIT:
            shown = clip_html(shown, DRAFT_SHOW_UNITS) + ELLIPSIS
        try:
            await self._out.call(
                self._chat_id,
                SendMessageDraft(
                    chat_id=self._chat_id, draft_id=self._id, text=shown, parse_mode="HTML"
                ),
            )
        except (TelegramAPIError, ValidationFailed) as exc:
            self._on = False  # the typing action carries on until the answer is final
            logger.info("draft failed", extra={"error_type": type(exc).__name__})


async def serve_turn(
    *,
    deps: BotDeps,
    out: TelegramOut,
    actor: Actor,
    chat_id: int,
    target: TurnTarget,
    text: str,
    lang: Language,
    attachment_id: AttachmentId | None = None,
) -> bool:
    """Run one turn and deliver its outcome. False when the plant is gone (nothing was sent but a note)."""
    request = ChatTurnRequest(plant_id=target.plant_id, text=text, attachment_id=attachment_id)
    head = f"{target.name_line}\n" if target.name_line else ""
    drafts = _Drafts(out, chat_id, deps.settings.tg_message_drafts)
    shown = ""
    terminal: TurnFinal | TurnRefused | TurnUnavailable | None = None
    try:
        async with working(out, chat_id):
            async for event in deps.chat.turn(request, actor):
                if isinstance(event, TextDelta):
                    shown += event.text
                    await drafts.show(head + shown)
                elif isinstance(event, FallbackNotice):
                    continue  # the partial text stays and the same draft carries on
                else:
                    terminal = event
    except NotFound:
        await out.send(chat_id, View(text=line(lang, "gone")))
        return False
    except (ValidationFailed, PermissionDenied):  # raised before the first event
        await out.send(chat_id, View(text=COPY.t(lang, "line.cant_answer")))
        return True
    if isinstance(terminal, TurnFinal):
        await _deliver(deps, out, chat_id, actor, target, head + terminal.text, terminal, lang)
    elif isinstance(terminal, TurnRefused):
        # the draft's text is never sent
        await out.send(chat_id, View(text=COPY.t(lang, "line.refused")))
    else:
        # a cut-off reply means the model was reached: only a real outage says the knowledge is unreachable
        cut_off = isinstance(terminal, TurnUnavailable) and terminal.reason == "truncated"
        await out.send(
            chat_id, View(text=COPY.t(lang, "line.cant_answer" if cut_off else "line.outage"))
        )
    return True


async def _deliver(
    deps: BotDeps,
    out: TelegramOut,
    chat_id: int,
    actor: Actor,
    target: TurnTarget,
    text: str,
    final: TurnFinal,
    lang: Language,
) -> None:
    """The final answer in valid parts; the last carries Save to notes. Plant answers are mapped."""
    parts = split_html(text) or [ELLIPSIS]
    for index, part in enumerate(parts):
        last = index == len(parts) - 1
        rows: tuple[tuple[Button, ...], ...] = ()
        if last and target.plant_id is not None:
            data = SaveCb(answer_id=int(final.message_id), plant_id=target.plant_id).pack()
            rows = ((Button(label=COPY.t(lang, "label.save"), callback_data=data),),)
        sent: SendResult = await out.send(chat_id, View(text=part, rows=rows))
        if sent.state is SendState.failed:
            logger.info("answer part not sent", extra={"error": sent.error})
            # the member must not read the tail of an answer as if it were the whole of it
            await out.send(chat_id, View(text=COPY.t(lang, "line.cant_answer")))
            return
        if sent.message_id is not None and target.plant_id is not None:
            await deps.message_map.record(chat_id, sent.message_id, target.plant_id)
    if target.plant_id is not None:
        missed = await send_suggestions(deps, out, chat_id, actor, final.suggestions, lang)
        if missed:  # the cursor is past them: one more go once the first pass is over
            await send_suggestions(deps, out, chat_id, actor, missed, lang)
