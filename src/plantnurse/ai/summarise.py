"""Route `summarise`: fold ended sessions into the rolling summary and propose record updates (Chat rule 12).

A session ends when it is idle, after a fallback-served turn, when the member's sessions are ended or when a
photo it sent is deleted. The turns of every session waiting for a summary (`pending`, plus the live one) go
in as fenced text; the answer replaces the rolling summary and its proposals are stored as pending
suggestions of a plant conversation. On failure the old summary stays and the session waits for the next run
of `ai.close_idle_sessions`. This module never applies a suggestion.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Literal
from zoneinfo import ZoneInfo

from plantnurse.ai.conversations import Conv, Conversations, NewSuggestion, SummaryWrite
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import CallContext, Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.layout import Parts
from plantnurse.ai.routes import FENCE_CAPS
from plantnurse.ai.schemas import chat as schema
from plantnurse.clock import Clock
from plantnurse.domain.ai import SummariseOutput
from plantnurse.domain.enums import ChatRole, Language, Route
from plantnurse.domain.errors import AIError
from plantnurse.domain.services import Users

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
MAX_SUMMARY_ATTEMPTS: Final = (
    3  # a session the model refuses or garbles is dropped after this many tries
)
# -------------------------------------------------------------------------------------------------

type Outcome = Literal["ok", "outage", "failed"]


@dataclass(frozen=True)
class Folded:
    outcome: Outcome
    summary: str | None = None
    suggestions: tuple[NewSuggestion, ...] = ()


class Summariser:
    def __init__(
        self,
        *,
        conversations: Conversations,
        gateway: Gateway,
        ports: Ports,
        clock: Clock,
        users: Callable[[], Users | None] = lambda: None,
    ) -> None:
        self._conversations = conversations
        self._gateway = gateway
        self._ports = ports
        self._clock = clock
        self._users = users

    async def _ukrainian(self, conv: Conv) -> bool:
        """Whether the member reads Ukrainian now, or the live session was told to reply in it."""
        users = self._users()
        if users is not None and (await users.member(conv.member_id)).language is Language.uk:
            return True
        return conv.live is not None and conv.live.get("lang") == Language.uk.value

    async def fold(self, conv: Conv, session_ids: list[str]) -> Folded:
        """One summarise call over the replayed turns of those sessions."""
        messages = await self._conversations.messages(conv.id, session_ids)
        turns = [m for m in messages if m.role in (ChatRole.user, ChatRole.assistant)]
        if not turns:
            return Folded("ok")  # nothing was said: nothing to fold
        cap = FENCE_CAPS["chat_message"]
        lines = []
        for m in turns:
            if m.role is ChatRole.user:
                lines.append(f"member: {fence('member_turn', 'user', m.text, cap)}")
            else:
                lines.append(f"assistant: {fence('assistant_turn', 'model', m.text, cap)}")
        zone = ZoneInfo(await self._ports.household.time_zone())
        on = (conv.last_activity_at or self._clock.now()).astimezone(zone).date()
        # rolling summaries stay English (i18n.md 5 rule 1); the prompt says "the language the member used"
        english = ["WRITE THE SUMMARY IN ENGLISH."] if await self._ukrainian(conv) else []
        parts = Parts(
            summary=None
            if not conv.rolling_summary
            else fence("summary", "model", conv.rolling_summary, FENCE_CAPS["summary"]),
            input_text="\n".join(
                [
                    f"CONVERSATION KIND: {'general' if conv.plant_id is None else 'plant'}",
                    f"SESSION DATE: {on.isoformat()}",
                    *english,
                    "TURNS, oldest first:",
                    *lines,
                ]
            ),
        )
        ctx = CallContext(
            plant_id=conv.plant_id, member_id=conv.member_id, conversation_id=conv.id,
            session_id=session_ids[-1],
        )  # fmt: skip
        try:
            result = await self._gateway.run(
                Route.summarise, parts, postprocess=schema.clamp(), ctx=ctx
            )
        except AIError:  # AIUnavailable, a rejected request or a fault of ours: try again next run
            logger.warning("summary not made: the service is not available")
            return Folded("outage")
        if not result.ok or not isinstance(result.output, SummariseOutput):
            return Folded("failed")
        return Folded("ok", result.output.summary, tuple(schema.new_suggestions(result.output)))

    async def close(self, conv: Conv, *, live: bool = True) -> Outcome:
        """Summarise the pending sessions and, with `live`, the live one. On success the conversation
        holds no session waiting; on failure it keeps them (a refused one is dropped after three tries)."""
        snapshot = conv.live if live else None
        ids = conv.pending + ([str(snapshot["id"])] if snapshot is not None else [])
        if not ids:
            return "ok"
        folded = await self.fold(conv, ids)
        state: dict[str, Any] = dict(conv.state)
        if folded.outcome == "outage":
            return "outage"
        if folded.outcome == "failed":
            state["attempts"] = conv.attempts + 1
            if state["attempts"] < MAX_SUMMARY_ATTEMPTS:
                await self._conversations.save_state(
                    conv.id, session_id=conv.session_id, state=state,
                    last_activity_at=conv.last_activity_at,
                )  # fmt: skip
                return "failed"
            logger.error("session dropped without a summary after repeated failures")
        for key in ("pending", "attempts"):
            state.pop(key, None)
        if live:
            state.pop("live", None)
        await self._conversations.write_summary(
            conv,
            SummaryWrite(
                summary=folded.summary or None,
                state=state,
                session_id=conv.session_id if not live else None,
                suggestions=list(folded.suggestions),
            ),
        )
        return "ok"

    async def park(self, conv: Conv) -> None:
        """A stale session whose summary failed: it moves to `pending` so a new session can start."""
        snapshot = conv.live
        if snapshot is None:
            return
        state = dict(conv.state)
        state.pop("live", None)
        state["pending"] = [*conv.pending, str(snapshot["id"])]
        await self._conversations.save_state(
            conv.id, session_id=None, state=state, last_activity_at=conv.last_activity_at
        )
