"""The navigator: one live screen per private chat (bot-framework.md sections 8 and 9.3).

The live screen is edited in place only while it is the latest message in the chat; otherwise a new screen
is sent and the old one retired (deleted under 47 hours, else edited to a stub). Photo to text is never an
edit. The record and back stack live in fsm_state (destiny nav) and survive a restart.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError

from plantnurse.bot.storage import NAV
from plantnurse.bot.ui.callbacks import (
    BACK_DATA,
    screen_button,
    screen_callback,
)
from plantnurse.bot.ui.constants import BACK_STACK_MAX, WORKING_AFTER_S
from plantnurse.bot.ui.copy import COPY, line
from plantnurse.bot.ui.out import EditOutcome, SendState
from plantnurse.bot.ui.text import CAPTION_LIMIT, esc, rendered_length
from plantnurse.bot.ui.working import working
from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    Button,
    ButtonIntent,
    Screen,
    ScreenParams,
    ScreenRef,
    View,
)
from plantnurse.domain.enums import ActorKind, Language
from plantnurse.domain.errors import NotFound, PermissionDenied

if TYPE_CHECKING:
    from plantnurse.bot.container import BotRuntime

logger = logging.getLogger(__name__)
__all__ = ["Navigator", "Redirect", "screen_button", "screen_callback"]

HOME = "home"
BACK_LABEL = COPY.t(
    Language.en, "nav.back"
)  # English; the chrome draws it in the reader's language


class Redirect(Exception):
    """Raised by a screen's render to show another screen instead, with this one beneath it on the stack.

    replace: the target takes this screen's place instead, so Back skips a screen that only redirects.
    """

    def __init__(
        self, name: str, params: ScreenParams | None = None, *, replace: bool = False
    ) -> None:
        super().__init__(f"redirect: {name}")
        self.name = name
        self.params = params
        self.replace = replace


def _ref_dict(ref: ScreenRef) -> dict[str, Any]:
    return {
        "name": ref.name,
        "params": ref.params.model_dump(mode="json") if ref.params is not None else {},
    }


class Navigator:
    def __init__(self, rt: BotRuntime, actor: Actor, chat_id: int) -> None:
        self._rt = rt
        self._actor = actor
        self._chat_id = chat_id

    @property
    def actor(self) -> Actor:
        return self._actor

    def with_actor(self, actor: Actor) -> Navigator:
        return Navigator(self._rt, actor, self._chat_id)

    def has_screen(self, name: str) -> bool:
        return self._rt.registry.screen(name) is not None

    def _guard(self) -> None:
        if self._actor.kind is ActorKind.none:
            raise PermissionDenied("navigate", self._actor.kind)

    # -- public --------------------------------------------------------------------------------
    async def open(
        self,
        name: str,
        params: ScreenParams | None = None,
        *,
        notice: str | None = None,
        replace: bool = False,
    ) -> None:
        """Show a screen; replace takes the place of the current one instead of stacking on it."""
        self._guard()
        async with self._rt.nav_lock(self._chat_id):
            await self._open(name, params, notice, replace=replace)

    async def refresh(self, *, notice: str | None = None) -> None:
        self._guard()
        async with self._rt.nav_lock(self._chat_id):
            rec = await self._read()
            ref = self._ref(rec)
            if rec is None or ref is None:
                await self._open(HOME, None, notice)
            else:
                await self._present(ref, self._stack(rec), notice, rec)

    async def back(self, *, notice: str | None = None) -> None:
        self._guard()
        async with self._rt.nav_lock(self._chat_id):
            rec = await self._read()
            stack = self._stack(rec)
            while rec is not None and stack:
                try:
                    await self._present(stack[-1], stack[:-1], notice, rec)
                    return
                except (
                    NotFound
                ):  # that entry cannot be shown now (plant gone): drop it, pop the next
                    stack = stack[:-1]
            await self._open(HOME, None, notice, on_open=False)  # Back never calls on_open

    async def home(self, *, notice: str | None = None) -> None:
        await self.open(HOME, notice=notice)

    async def current(self) -> ScreenRef | None:
        return self._ref(await self._read())

    async def parent(self) -> ScreenRef | None:
        """The screen Back would return to, or None."""
        stack = self._stack(await self._read())
        return stack[-1] if stack else None

    async def message_id(self) -> int | None:
        rec = await self._read()
        return None if rec is None else int(rec["message_id"])

    async def unavailable(self, key: str, message_id: int) -> None:
        """A tap on an unavailable button: on the live screen, redraw it with the button's reason."""
        self._guard()
        async with self._rt.nav_lock(self._chat_id):
            rec = await self._read()
            ref = self._ref(rec)
            if rec is None or ref is None or int(rec["message_id"]) != message_id:
                return
            await self._present(ref, self._stack(rec), None, rec, unavailable_key=key)

    def working(
        self, action: Literal["typing", "upload_photo"] = "typing"
    ) -> AbstractAsyncContextManager[None]:
        return self._working(action)

    @asynccontextmanager
    async def _working(self, action: Literal["typing", "upload_photo"]) -> AsyncIterator[None]:
        rec = await self._read()
        ref = self._ref(rec)
        message_id: int | None = None
        view: View | None = None
        if rec is not None and ref is not None:
            latest = await self._rt.out.latest_message_id(self._chat_id)
            if latest == int(rec["message_id"]):
                message_id = int(rec["message_id"])
                screen, params = self._screen_of(ref)
                ctx = await self._rt.context(self._actor, self._chat_id)
                try:
                    view = self._build(
                        await screen.render(ctx, params), self._stack(rec), None, ctx.lang
                    )
                except Redirect:
                    view = None
        async with working(
            self._rt.out,
            self._chat_id,
            action=action,
            message_id=message_id,
            view=view,
            lang=await self._rt.language(self._actor),
        ):
            yield

    @asynccontextmanager
    async def _slow_render(self, rec: dict[str, Any] | None) -> AsyncIterator[None]:
        """While a new screen is still rendering after WORKING_AFTER_S, show the working state on the live one."""

        async def show() -> None:
            await self._rt.out.clock.sleep(WORKING_AFTER_S)
            try:
                async with self._working("upload_photo"):
                    await asyncio.Event().wait()  # until the render ends and this task is cancelled
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.info("working state failed", extra={"error_type": type(exc).__name__})

        if rec is None:
            yield
            return
        task = asyncio.ensure_future(show())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    # -- records -------------------------------------------------------------------------------
    async def _read(self) -> dict[str, Any] | None:
        return await self._rt.storage.read_record(self._chat_id, NAV)

    def _screen_of(self, ref: ScreenRef) -> tuple[Screen[Any], ScreenParams]:
        screen = self._rt.registry.screen(ref.name)
        if screen is None:
            raise NotFound(entity="screen", id=ref.name)
        params = ref.params if ref.params is not None else screen.params_model()
        return screen, params

    def _load_ref(self, raw: dict[str, Any]) -> ScreenRef | None:
        screen = self._rt.registry.screen(str(raw.get("name")))
        if screen is None:
            return None
        try:
            params = screen.params_model.model_validate(raw.get("params") or {})
        except (
            ValidationError
        ):  # an older release stored it; a screen with required params has no defaults
            return None
        return ScreenRef(name=screen.name, params=params)

    def _ref(self, rec: dict[str, Any] | None) -> ScreenRef | None:
        return None if rec is None else self._load_ref(rec["screen"])

    def _stack(self, rec: dict[str, Any] | None) -> list[ScreenRef]:
        if rec is None:
            return []
        refs = (self._load_ref(raw) for raw in rec.get("stack", []))
        return [r for r in refs if r is not None]

    # -- opening -------------------------------------------------------------------------------
    def _resolve(
        self, name: str, params: ScreenParams | None, notice: str | None, lang: Language
    ) -> tuple[ScreenRef, str | None]:
        screen = self._rt.registry.screen(name)
        if screen is None:
            if self._rt.settings.env in ("dev", "test"):
                raise NotFound(entity="screen", id=name)
            logger.error("unknown screen", extra={"screen": name})
            return self._resolve(HOME, None, notice, lang)
        if screen.admin_only and not self._actor.is_admin:
            return self._resolve(HOME, None, line(lang, "permission"), lang)
        if params is None or not isinstance(params, screen.params_model):
            params = screen.params_model()
        return ScreenRef(name=screen.name, params=params), notice

    async def _open(
        self,
        name: str,
        params: ScreenParams | None,
        notice: str | None,
        *,
        on_open: bool = True,
        replace: bool = False,
    ) -> None:
        ref, notice = self._resolve(name, params, notice, await self._rt.language(self._actor))
        rec = await self._read()
        current = self._ref(rec)
        stack = self._stack(rec)
        if ref.name == HOME:
            stack = []
        elif current is not None and current.name != ref.name and not replace:
            stack = [*stack, current][-BACK_STACK_MAX:]
        # Rule 13: a different screen than the current one is an arrival; the same name is paging or refresh.
        screen = self._rt.registry.screen(ref.name)
        reopens = getattr(
            screen, "reopen_arrives", False
        )  # opt-in: a tap on the open screen is an arrival
        arrival = on_open and (current is None or current.name != ref.name or reopens)
        await self._present(ref, stack, notice, rec, on_open=arrival)

    # -- rendering -----------------------------------------------------------------------------
    def _chrome(
        self, view: View, has_stack: bool, lang: Language
    ) -> tuple[tuple[Button, ...], ...]:
        reg = self._rt.registry
        rows = list(view.rows)
        if view.back and has_stack:
            rows.append((Button(label=COPY.t(lang, "nav.back"), callback_data=BACK_DATA),))
        bottom = [
            screen_button(reg, COPY.t(lang, "nav.home"), "home"),
            screen_button(reg, COPY.t(lang, "nav.today"), "today"),
        ]
        if reg.screen("add_plant") is not None:
            bottom.append(screen_button(reg, COPY.t(lang, "nav.add_plant"), "add_plant"))
        else:
            bottom.append(
                Button(
                    label=COPY.t(lang, "nav.add_plant"),
                    intent=ButtonIntent.unavailable,
                    key="add_plant",
                    reason=line(lang, "unavailable"),
                )
            )
        rows.append(tuple(bottom))
        return tuple(rows)

    def _build(
        self, view: View, stack: list[ScreenRef], notice: str | None, lang: Language
    ) -> View:
        text = view.text if notice is None else f"{esc(notice)}\n\n{view.text}"
        photo = view.photo
        if photo is not None and rendered_length(text) > CAPTION_LIMIT:
            photo = None  # a long caption is shown as a text screen without the photo
        return View(text=text, photo=photo, rows=self._chrome(view, bool(stack), lang), back=False)

    async def _present(
        self,
        ref: ScreenRef,
        stack: list[ScreenRef],
        notice: str | None,
        rec: dict[str, Any] | None,
        *,
        unavailable_key: str | None = None,
        on_open: bool = False,
    ) -> None:
        ctx = await self._rt.context(self._actor, self._chat_id)
        arrived = on_open
        for _ in range(3):  # a redirect may chain once or twice, not forever
            screen, params = self._screen_of(ref)
            if screen.admin_only and not self._actor.is_admin:  # a stale entry of a demoted admin
                ref, notice = self._resolve(HOME, None, line(ctx.lang, "permission"), ctx.lang)
                stack = []
                continue
            try:
                async with self._slow_render(rec):
                    if on_open:
                        on_open = False  # once, for the screen that was opened
                        await screen.on_open(ctx, params)
                    raw = await screen.render(ctx, params)
            except Redirect as redirect:
                if not redirect.replace:
                    stack = [*stack, ref][-BACK_STACK_MAX:]
                ref, notice = self._resolve(redirect.name, redirect.params, notice, ctx.lang)
                on_open = arrived  # an arrival that is redirected arrives at the target
                continue
            break
        else:
            raise NotFound(entity="screen", id=ref.name)
        view = self._build(raw, stack, notice, ctx.lang)
        if unavailable_key is not None:
            reason = next(
                (
                    b.reason
                    for row in view.rows
                    for b in row
                    if b.intent is ButtonIntent.unavailable and b.key == unavailable_key
                ),
                None,
            )
            if reason is not None:
                view = self._build(raw, stack, reason, ctx.lang)
        await self._deliver(view, ref, stack, rec, ctx.lang)

    async def _deliver(
        self,
        view: View,
        ref: ScreenRef,
        stack: list[ScreenRef],
        rec: dict[str, Any] | None,
        lang: Language,
    ) -> None:
        rt, chat = self._rt, self._chat_id
        old_id = int(rec["message_id"]) if rec else None
        old_photo = bool(rec["photo"]) if rec else False
        new_photo = view.photo is not None
        latest = await rt.out.latest_message_id(chat)
        gone = False
        if old_id is not None and old_id == latest and not (old_photo and not new_photo):
            outcome = await rt.out.edit(chat, old_id, view, was_photo=old_photo)
            if outcome in (EditOutcome.edited, EditOutcome.not_modified, EditOutcome.superseded):
                await self._save(ref, stack, old_id, new_photo, rec["sent_at"] if rec else None)
                return
            gone = outcome is EditOutcome.not_found
        result = await rt.out.send(chat, view)
        if result.state is SendState.uncertain and old_id is not None and not gone:
            # The new screen may have landed with its reply lost; the old one must not keep live buttons next to it.
            logger.warning("screen send uncertain; old screen stubbed")
            await self._stub(old_id, old_photo, "screen_stub_unsure", lang)
        if result.state is not SendState.sent or result.message_id is None:
            logger.error(
                "screen not sent", extra={"state": result.state.value, "error": result.error}
            )
            return
        await self._save(ref, stack, result.message_id, new_photo, None)
        if old_id is not None and not gone:
            await self._retire(old_id, old_photo, rec["sent_at"] if rec else None, lang)

    async def _save(
        self,
        ref: ScreenRef,
        stack: list[ScreenRef],
        message_id: int,
        photo: bool,
        sent_at: str | None,
    ) -> None:
        record = {
            "message_id": message_id,
            "photo": photo,
            "sent_at": sent_at or self._rt.clock.now().isoformat(),
            "screen": _ref_dict(ref),
            "stack": [_ref_dict(r) for r in stack],
        }
        await self._rt.storage.write_record(self._chat_id, NAV, record)

    async def _retire(
        self, message_id: int, photo: bool, sent_at: str | None, lang: Language
    ) -> None:
        """Delete the old screen when it is under 47 hours old; else, or when that fails, a stub."""
        out = self._rt.out
        deleted = False
        age_ok = False
        if sent_at is not None:
            age = self._rt.clock.now() - datetime.fromisoformat(sent_at)
            age_ok = age < DEFAULTS.nav_screen_delete_under
        if age_ok:
            deleted = await out.delete(self._chat_id, message_id)
        if not deleted:
            await self._stub(message_id, photo, "screen_stub", lang)

    async def _stub(self, message_id: int, photo: bool, key: str, lang: Language) -> None:
        self._rt.out.edit(
            self._chat_id,
            message_id,
            View(text=line(lang, key), rows=(), back=False),
            was_photo=photo,
        )
