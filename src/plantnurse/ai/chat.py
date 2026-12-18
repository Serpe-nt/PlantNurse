"""The Chat protocol: sessions whose cached prefix never changes, guarded answers, the conversation store.

A turn (ai-routes.md Chat) validates the request, serialises on the conversation, reuses the live session's
snapshot (or starts one), appends the replayed turns, the new message and, when the plant changed, a system
message, streams the answer, sanitises it to Telegram HTML, checks it against any watering or feeding hold,
and stores the turn. A refusal, an outage or a truncated answer is stored flagged and never replayed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Final

from plantnurse.ai.conversations import Conv, Conversations, Msg, NewMsg
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.fence import entries, fence
from plantnurse.ai.gateway import CallContext, Discard, Gateway, RouteResult
from plantnurse.ai.guard_check import GuardChecker
from plantnurse.ai.guard_context import Ports, build_guard
from plantnurse.ai.html import plain_text, sanitise
from plantnurse.ai.images import fetch
from plantnurse.ai.layout import Image, latest_prompt, load_prompt
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.sessions import (
    Item,
    Snapshot,
    build_parts,
    cap_text,
    general_guard,
    language_note,
    opening_language_line,
    user_text,
)
from plantnurse.ai.summarise import Summariser
from plantnurse.clock import Clock
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    ChatEvent,
    ChatTurnRequest,
    EndSessionsResult,
    FallbackNotice,
    Suggestion,
    TextDelta,
    TurnFinal,
    TurnRefused,
    TurnUnavailable,
)
from plantnurse.domain.enums import ActorKind, ChatRole, Language, PhotoSize, Route
from plantnurse.domain.errors import (
    AIError,
    NotAvailable,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from plantnurse.domain.ids import (
    AttachmentId,
    ChatMessageId,
    MemberId,
    SuggestionId,
)
from plantnurse.domain.services import Attachment, Plant, Users

logger = logging.getLogger(__name__)

_MEMBERS: Final = (ActorKind.admin, ActorKind.helper)


class ReplayBroken(Exception):
    """A photo of the live session is gone or changed: the session cannot be replayed byte for byte."""


@dataclass(frozen=True)
class _Turn:
    conversation: Conv
    member_id: MemberId
    request: ChatTurnRequest
    plant: Plant | None
    attachment: Attachment | None
    lang: Language


class SqlChat:
    def __init__(
        self,
        *,
        conversations: Conversations,
        summariser: Summariser,
        guard_checker: GuardChecker,
        gateway: Gateway,
        ports: Ports,
        dossiers: Callable[[], Dossiers],
        users: Callable[[], Users | None],
        clock: Clock,
    ) -> None:
        self._conversations = conversations
        self._summariser = summariser
        self._guard_checker = guard_checker
        self._gateway = gateway
        self._ports = ports
        self._dossiers = dossiers
        self._users = users
        self._clock = clock
        self._locks: dict[int, asyncio.Lock] = {}

    def lock(self, conversation_id: int) -> asyncio.Lock:
        """Turns, session closing and purges of one conversation never overlap."""
        return self._locks.setdefault(int(conversation_id), asyncio.Lock())

    # -- turn ---------------------------------------------------------------------------------
    async def turn(self, request: ChatTurnRequest, actor: Actor) -> AsyncIterator[ChatEvent]:
        member_id = await self._member(actor, "turn")
        plant, attachment = await self._validate(request)
        conv = await self._conversations.get_or_create(member_id, request.plant_id)
        async with self.lock(conv.id):
            fresh = await self._conversations.get(conv.id)
            assert fresh is not None
            turn = _Turn(
                fresh, member_id, request, plant, attachment, await self._language(member_id)
            )
            async for event in self._run(turn):
                yield event

    async def _member(self, actor: Actor, operation: str) -> MemberId:
        if actor.kind not in _MEMBERS or actor.member_id is None:
            raise PermissionDenied(operation, actor.kind)
        users = self._users()
        if users is not None and (await users.member(actor.member_id)).removed_at is not None:
            raise PermissionDenied(operation, actor.kind)
        return actor.member_id

    async def _language(self, member_id: MemberId) -> Language:
        """The asker's language (English when no Users is wired)."""
        users = self._users()
        return Language.en if users is None else (await users.member(member_id)).language

    async def _validate(self, request: ChatTurnRequest) -> tuple[Plant | None, Attachment | None]:
        plant = (
            None
            if request.plant_id is None
            else await self._ports.inventory.plant(request.plant_id)
        )
        attachment = None
        if request.attachment_id is not None:
            if request.plant_id is None:
                raise ValidationFailed("attachment_id", "no_plant")
            attachment = await self._ports.photos.attachment(request.attachment_id)
            if attachment.plant_id != request.plant_id:
                raise ValidationFailed("attachment_id", "other_plant")
        if not request.text.strip() and attachment is None:
            raise ValidationFailed("text", "empty")
        return plant, attachment

    async def _run(self, t: _Turn) -> AsyncIterator[ChatEvent]:
        conv, request = t.conversation, t.request
        route = Route.chat if request.plant_id is not None else Route.general_chat
        conv, snapshot = await self._live(conv)
        started = snapshot is None
        try:
            if snapshot is None:
                snapshot = await self._start(conv, t.plant, t.lang)
            items = [
                await self._item(m)
                for m in await self._conversations.messages(conv.id, [snapshot.id])
            ]
            image = None
            if t.attachment is not None:
                stored = (await fetch(self._ports.photos, [t.attachment.id], route)).stored[0]
                image = stored
            new = Item(
                ChatRole.user,
                user_text(request.text),
                () if image is None else (Image(image.media_type, image.data),),
            )
            # what the note is built from is what the model is told about, even if the plant changes mid-stream
            note, seen_hash, seen_care = (
                (None, snapshot.known_dossier_hash, snapshot.known_care_revision)
                if started
                else await self._change_note(snapshot, t.plant)
            )
            # one system message after the new user message: the language line joins any change note
            if (line := language_note(t.lang, snapshot.lang)) is not None:
                note = line if note is None else f"{note}\n{line}"
            items.append(new)
            if note is not None:
                items.append(Item(ChatRole.system, note))
        except DateGuardViolation:  # a volatile value reached the dossier: no request
            logger.error(
                "chat dossier refused by the date guard",
                extra={"conversation_id": int(conv.id), "plant_id": request.plant_id},
            )
            await self._end(conv)
            yield TurnUnavailable(kind="unavailable", reason="unavailable")
            return
        except (
            NotFound,
            ReplayBroken,
        ):  # a photo of the session is gone: it ends, the next message starts fresh
            logger.warning("chat session ended: a photo it sent is no longer available")
            await self._end(conv)
            yield TurnUnavailable(kind="unavailable", reason="unavailable")
            return
        refs = (
            None
            if image is None
            else [
                {
                    "attachment_id": int(request.attachment_id or 0),
                    "sha256": image.sha256,
                    "size": PhotoSize.px1568.value,
                }
            ]
        )
        user_row = NewMsg(snapshot.id, ChatRole.user, cap_text(request.text), refs)
        ctx = snapshot.context(
            CallContext(plant_id=request.plant_id, member_id=t.member_id, conversation_id=conv.id)
        )
        draft: list[str] = []
        result: RouteResult | None = None
        failure: AIError | None = None
        try:
            async for item in self._gateway.stream(
                route, build_parts(snapshot, items), binding=snapshot.binding(), ctx=ctx
            ):
                if isinstance(item, TextDelta):
                    draft.append(item.text)
                    yield item
                elif isinstance(item, FallbackNotice):
                    yield item
                elif isinstance(item, RouteResult):
                    result = item
                elif not isinstance(item, Discard):
                    continue
        except AIError as exc:  # outage, a rejected request, a date guard fault: a kind message
            failure = exc
        if failure is not None or result is None or not result.ok:
            event = self._failed(result)
            flagged = isinstance(event, TurnRefused)
            await self._store_failed(conv, snapshot, user_row, "".join(draft), flagged, result)
            yield event
            return
        assert isinstance(result.output, str)
        text = sanitise(result.output)
        # nothing to show or replay (Chat rule 10): an empty text block would break the session
        if not plain_text(text).strip():
            logger.warning(
                "chat answer empty after sanitising", extra={"conversation_id": int(conv.id)}
            )
            await self._store_failed(conv, snapshot, user_row, "", False, result)
            yield TurnUnavailable(kind="unavailable", reason="unavailable")
            return
        if t.plant is not None:
            gctx = CallContext(
                plant_id=t.plant.id, member_id=t.member_id, conversation_id=conv.id,
                session_id=snapshot.id,
            )  # fmt: skip
            lines = await self._corrections(t.plant, text, gctx, t.lang)
        else:
            lines = ()
        if lines:
            text = "\n".join([text, *lines])
        rows = [user_row]
        if note is not None:
            rows.append(NewMsg(snapshot.id, ChatRole.system, note))
        rows.append(
            NewMsg(
                snapshot.id,
                ChatRole.assistant,
                text,
                None,
                result.served_model,
                ai_call_id=result.ai_call_id,
            )
        )
        ids = await self._conversations.add_messages(conv.id, rows)
        snapshot.known_dossier_hash, snapshot.known_care_revision = seen_hash, seen_care
        snapshot.lang = t.lang.value
        snapshot.last_response_id = result.response_id
        snapshot.ended = result.fallback_served
        state = dict(conv.state)
        state["live"] = snapshot.to_json()
        fresh = await self._conversations.fresh(conv.id, conv.cursor)
        if fresh:
            state["cursor"] = max(int(s.suggestion_id) for s in fresh)
        await self._conversations.save_state(
            conv.id, session_id=snapshot.id, state=state, last_activity_at=self._clock.now()
        )
        yield TurnFinal(
            kind="final",
            conversation_id=conv.id,
            message_id=ids[-1],
            plant_id=request.plant_id,
            text=text,
            correction_appended=bool(lines),
            served_model=result.served_model or ROUTES[route].model,
            fallback_served=result.fallback_served,
            session_ended=result.fallback_served,
            suggestions=fresh,
        )
        if result.fallback_served:  # best effort: the next run of the idle job retries a failure
            latest = await self._conversations.get(conv.id)
            if latest is not None:
                await self._end(latest)

    def _failed(self, result: RouteResult | None) -> TurnRefused | TurnUnavailable:
        if result is not None and result.outcome == "refused":
            return TurnRefused(kind="refused", refusal_category=result.refusal_category)
        truncated = result is not None and result.outcome == "truncated"
        return TurnUnavailable(
            kind="unavailable", reason="truncated" if truncated else "unavailable"
        )

    async def _store_failed(
        self,
        conv: Conv,
        snapshot: Snapshot,
        user_row: NewMsg,
        draft: str,
        refused: bool,
        result: RouteResult | None,
    ) -> None:
        """The user message and any draft are kept for audit, flagged, and never replayed."""
        rows = [
            NewMsg(
                user_row.session_id,
                user_row.role,
                user_row.text,
                user_row.image_refs,
                refused=refused,
                replay=False,
            )
        ]
        if draft:
            rows.append(
                NewMsg(snapshot.id, ChatRole.assistant, draft, None,
                       None if result is None else result.served_model, refused=refused, replay=False,
                       ai_call_id=None if result is None else result.ai_call_id)
            )  # fmt: skip
        await self._conversations.add_messages(conv.id, rows)

    # -- sessions -----------------------------------------------------------------------------
    async def _live(self, conv: Conv) -> tuple[Conv, Snapshot | None]:
        """The live snapshot, or None after closing a stale or ended session first."""
        live = conv.live
        if live is None:
            return conv, None
        snapshot = Snapshot.from_json(live)
        idle = (
            self._clock.now() - (conv.last_activity_at or self._clock.now())
            >= DEFAULTS.ai_session_idle
        )
        if not snapshot.ended and not idle:
            return conv, snapshot
        await self._end(conv)
        latest = await self._conversations.get(conv.id)
        assert latest is not None
        return latest, None

    async def _end(self, conv: Conv) -> None:
        """Summarise the session; when that fails it waits for the idle job and a new one may start."""
        if await self._summariser.close(conv) != "ok":
            latest = await self._conversations.get(conv.id)
            if latest is not None:
                await self._summariser.park(latest)

    async def _start(self, conv: Conv, plant: Plant | None, lang: Language) -> Snapshot:
        route = Route.chat if plant is not None else Route.general_chat
        a = load_prompt(PROMPT_SHARED)
        r = latest_prompt(ROUTES[route].prompt_name)
        summary = (
            None
            if not conv.rolling_summary
            else fence("summary", "model", conv.rolling_summary, FENCE_CAPS["summary"])
        )
        if plant is None:
            b, g, dossier_hash, care = (
                None,
                await general_guard(self._ports, self._clock),
                None,
                None,
            )
        else:
            dossier = await self._dossiers().ensure(plant.id)
            b = dossier.text
            g = (await build_guard(self._ports, self._clock, plant)).text
            dossier_hash, care = dossier.text_hash, plant.care_state_revision
        if (line := opening_language_line(lang)) is not None:
            g = f"{g}\n{line}"
        return Snapshot(
            id=Snapshot.new_id(),
            a={"version": a.version, "text": a.text},
            r={"version": r.version, "text": r.text},
            b=b, s=summary, g=g,
            dossier_hash=dossier_hash, care_revision=care,
            known_dossier_hash=dossier_hash, known_care_revision=care, lang=lang.value,
        )  # fmt: skip

    async def _change_note(
        self, snapshot: Snapshot, plant: Plant | None
    ) -> tuple[str | None, str | None, int | None]:
        """What changed since the model was last told (a system message, or None) and the dossier hash and
        care revision that message was built from: those become the snapshot's known values."""
        if plant is None:
            return None, None, None
        dossier = await self._dossiers().ensure(plant.id)
        fresh = await self._ports.inventory.plant(plant.id)
        seen = (dossier.text_hash, fresh.care_state_revision)
        reasons = []
        if dossier.text_hash != snapshot.known_dossier_hash:
            reasons.append(
                "the plant's dossier changed (facts, placement, status, diagnosis or notes)"
            )
        if fresh.care_state_revision != snapshot.known_care_revision:
            reasons.append("care entries or readings changed")
        if not reasons:
            return None, *seen
        guard = await build_guard(self._ports, self._clock, fresh)
        lines = [
            "Update: "
            + "; ".join(reasons)
            + ". What follows is current and replaces the earlier facts and advice.",
        ]
        if dossier.text_hash != snapshot.known_dossier_hash:
            # only the changed lines (their values stay fenced); the whole dossier is not repeated
            # the base is the text the model was last told (the session start's until a turn moved on)
            known = snapshot.known_dossier_hash or ""
            base = snapshot.dossier_texts.get(known)
            if base is None and known == snapshot.dossier_hash:
                base = snapshot.b or ""  # nothing changed since the session start
            now = entries(dossier.text)
            if base is None:
                # a session that a 1.0.0 process moved on (it stored no texts): what the model was last told is
                # not recoverable, so the whole dossier is restated and every older dossier line is replaced
                snapshot.dossier_texts = {dossier.text_hash: dossier.text}
                lines += [
                    "The dossier in full, as it reads now (it replaces every earlier dossier line):",
                    *now,
                ]
            else:
                snapshot.dossier_texts = {known: base, dossier.text_hash: dossier.text}
                was = entries(base)
                if added := [x for x in now if x not in was]:
                    lines += ["Dossier lines that changed, as they read now:", *added]
                if gone := [x for x in was if x not in now]:
                    lines += ["Dossier lines no longer true:", *gone]
        lines.append(guard.text)
        return "\n".join(lines), *seen

    async def _item(self, m: Msg) -> Item:
        if m.role is ChatRole.user:
            return Item(m.role, user_text(m.text), await self._replay_images(m))
        return Item(m.role, m.text)

    async def _replay_images(self, m: Msg) -> tuple[Image, ...]:
        out: list[Image] = []
        for ref in m.image_refs:
            stored = await self._ports.photos.stored(
                AttachmentId(ref["attachment_id"]), PhotoSize.px1568
            )
            if stored.sha256 != ref["sha256"]:
                raise ReplayBroken
            out.append(Image(stored.media_type, stored.data))
        return tuple(out)

    async def _corrections(
        self, plant: Plant, answer: str, ctx: CallContext, lang: Language
    ) -> tuple[str, ...]:
        try:
            advice = await self._ports.engine.guarded_advice(plant.id)
        except NotAvailable:  # no hold is known; the prompt already forbids watering advice then
            logger.warning("guard check skipped: guarded advice not available")
            return ()
        return await self._guard_checker.correction(advice.holds, answer, ctx, lang)

    # -- ending sessions ----------------------------------------------------------------------
    async def end_member_sessions(self, member_id: MemberId, purge: bool) -> EndSessionsResult:
        users = self._users()
        if users is not None:
            await users.member(member_id)  # NotFound for an unknown member
        summarised = 0
        for conv in await self._conversations.of_member(member_id):
            async with self.lock(conv.id):
                latest = await self._conversations.get(conv.id)
                if latest is None or (latest.live is None and not latest.pending):
                    continue
                if await self._summariser.close(latest) == "ok":
                    summarised += 1
        deleted = await self._conversations.delete_member(member_id) if purge else 0
        return EndSessionsResult(sessions_summarised=summarised, conversations_deleted=deleted)

    async def close_idle_sessions(self) -> None:
        """The job `ai.close_idle_sessions`: idle and ended sessions are summarised, failures retried."""
        now = self._clock.now()
        for conv in await self._conversations.with_session_work():
            try:
                async with self.lock(conv.id):
                    latest = await self._conversations.get(conv.id)
                    if latest is None:
                        continue
                    live = latest.live
                    stale = live is not None and (
                        bool(live.get("ended"))
                        or now - (latest.last_activity_at or now) >= DEFAULTS.ai_session_idle
                    )
                    if stale:
                        await self._summariser.close(latest)
                    elif latest.pending:
                        await self._summariser.close(latest, live=False)
            except Exception:  # one conversation never stops the others
                logger.exception(
                    "closing an idle session failed", extra={"conversation_id": int(conv.id)}
                )

    async def photo_deleted(self, attachment_id: AttachmentId) -> None:
        """Subscriber `ai.chat_photo_deleted`: a live session that sent the photo ends and is summarised."""
        for conv in await self._conversations.with_session_work():
            live = conv.live
            if live is None or not await self._conversations.sent_attachment(
                str(live["id"]), attachment_id
            ):
                continue
            async with self.lock(conv.id):
                latest = await self._conversations.get(conv.id)
                if latest is not None and latest.live is not None:
                    await self._end(latest)

    # -- suggestions and answers --------------------------------------------------------------
    async def pending_suggestions(self, member_id: MemberId) -> tuple[Suggestion, ...]:
        return await self._conversations.pending(member_id)

    async def resolve_suggestion(
        self, suggestion_id: SuggestionId, accepted: bool, actor: Actor
    ) -> Suggestion:
        found = await self._conversations.suggestion(suggestion_id)
        if found is None:
            raise NotFound("suggestion", suggestion_id)
        if actor.kind is not ActorKind.admin and (
            actor.member_id is None or actor.member_id != found.member_id
        ):
            raise PermissionDenied("resolve_suggestion", actor.kind)
        return await self._conversations.resolve(suggestion_id, accepted)

    async def answer_text(self, message_id: ChatMessageId, actor: Actor) -> str:
        found = await self._conversations.message(message_id)
        if found is None or found[0].role is not ChatRole.assistant or not found[0].replay:
            raise NotFound("chat_message", message_id)
        message, owner = found
        if actor.kind is not ActorKind.admin and (
            actor.member_id is None or actor.member_id != owner
        ):
            raise PermissionDenied("answer_text", actor.kind)
        return plain_text(message.text)
