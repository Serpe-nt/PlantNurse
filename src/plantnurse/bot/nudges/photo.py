"""Photo requests: "Send photo" waits for the next photo in that chat, attaches it and compares it.

The comparison runs through the PhotoComparison protocol under the working state; its result is shown on
the sheet. An inconclusive result changes no status and offers a retake.
"""

from __future__ import annotations

import io
import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

import aiohttp
from aiogram.exceptions import TelegramAPIError
from aiogram.methods import GetFile
from aiogram.types import Message

from plantnurse.bot.nudges.constants import PHOTO_WAIT
from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.pages import show_sheet
from plantnurse.bot.nudges.render import make_ctx
from plantnurse.bot.nudges.runtime import Nudges, PhotoResult
from plantnurse.bot.nudges.sheets import render_sheet
from plantnurse.bot.plants.common import photo_failure_line
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.working import working
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import BotDeps, PhotoBatch, ScreenContext
from plantnurse.domain.enums import PhotoSource, TaskResponse, TaskState
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import NudgePage
from plantnurse.domain.services import CompletionInput

logger = logging.getLogger(__name__)


def photo_part(message: Message) -> tuple[str, str] | None:
    """(file ID, file unique ID) of a photo message or an image document."""
    if message.photo:
        return message.photo[-1].file_id, message.photo[-1].file_unique_id
    doc = message.document
    if doc is not None and (doc.mime_type or "").startswith("image/"):
        return doc.file_id, doc.file_unique_id
    return None


async def fetch_file(out: TelegramOut, message: Message, file_id: str) -> bytes:
    info = await out.call(message.chat.id, GetFile(file_id=file_id))
    assert info.file_path is not None and message.bot is not None
    buffer = io.BytesIO()
    await message.bot.download_file(info.file_path, destination=buffer)
    return buffer.getvalue()


def photo_fallback(rt: Nudges) -> Callable[..., Awaitable[bool]]:
    async def handle(
        batch: PhotoBatch,
        *,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> bool:
        wait = rt.mem.waits.get(batch.chat_id)
        if wait is None:
            return False
        if ctx.now - wait.since > PHOTO_WAIT:
            rt.mem.waits.pop(batch.chat_id, None)
            return False
        rt.mem.waits.pop(batch.chat_id, None)
        try:
            occ = await deps.tasks.get(wait.occurrence_id)
            plant = await deps.inventory.plant(occ.plant_id)
        except NotFound:
            return False
        notice = None
        if occ.state not in (
            TaskState.open,
            TaskState.snoozed,
        ):  # replaced since "Send photo" was tapped
            newer = [o for o in await deps.tasks.open_for_plant(plant.id) if o.kind is occ.kind]
            if newer:
                occ = newer[0]  # the photo answers the open request
            else:
                notice = COPY.t(ctx.lang, "line.photo_kept")
        later = None
        failed: Exception | None = None
        # each album part stands alone: a bad one never undoes a saved one
        for message in batch.messages:
            found = photo_part(message)
            if found is None:
                continue
            try:
                att = await deps.photos.add(
                    actor,
                    plant.id,
                    await fetch_file(out, message, found[0]),
                    source=PhotoSource.photo_request,
                    operation_id=f"tg:{message.chat.id}:{message.message_id}:{found[1]}"[:64],
                    album_id=batch.media_group_id,
                )
            except (
                ValidationFailed,
                TelegramAPIError,
                aiohttp.ClientError,
                OSError,  # TimeoutError is one
            ) as exc:  # a file Telegram will not hand over
                failed = exc
                continue
            later = later or att
        if failed is not None:
            why = photo_failure_line(failed, ctx.lang)
            notice = why if notice is None else f"{notice} {why}"
        page = (
            await deps.nudge_store.page_at(batch.chat_id, wait.message_id)
            if wait.message_id
            else None
        )
        if later is None:
            rt.mem.waits[batch.chat_id] = wait  # still waiting: say so
            await redraw(rt, nav, actor, page, occ.id, notice)
            return True
        if wait.complete:
            await deps.tasks.complete(
                actor,
                occ.id,
                plant.care_state_revision,
                CompletionInput(response=TaskResponse.photo_sent, attachment_id=later.id),
                operation_id=f"tg:{batch.chat_id}:{later.id}:photo",
            )
        outcome = PhotoResult("failed", "", None)
        try:
            async with await hold(rt, nav, actor, page, occ.id, out, batch.chat_id):
                found_result = await deps.photo_comparison.compare(plant.id, later.id)
            if found_result.inconclusive_reason in ("unavailable", "invalid_output"):
                pass  # the API was not usable: that is not the photo's fault, so "failed" (with Retake)
            elif found_result.inconclusive_reason == "no_earlier_photo":
                outcome = PhotoResult("first", "", None)  # nothing was compared: say so
            else:
                outcome = PhotoResult(
                    found_result.outcome.value, found_result.evidence, found_result.retake_hint
                )
        except Exception as exc:  # the photo is saved; the comparison is the part that may fail
            logger.error("photo comparison failed", extra={"error_type": type(exc).__name__})
        rt.mem.photos[(batch.chat_id, occ.id)] = outcome
        await redraw(rt, nav, actor, page, occ.id, notice)
        return True

    return handle


async def hold(
    rt: Nudges,
    nav: Navigator,
    actor: Actor,
    page: NudgePage | None,
    occ_id: OccurrenceId,
    out: TelegramOut,
    chat_id: int,
) -> AbstractAsyncContextManager[None]:
    """The working state: on a nudge page the sheet gets the working line; on a screen the navigator's."""
    if page is None:
        return nav.working()
    view = await render_sheet(await make_ctx(rt, actor), chat_id, occ_id, surface="page")
    return working(
        out, chat_id, message_id=page.message_id, view=view, lang=await rt.language(actor)
    )


async def redraw(
    rt: Nudges,
    nav: Navigator,
    actor: Actor,
    page: NudgePage | None,
    occ_id: OccurrenceId,
    notice: str | None = None,
) -> None:
    if page is None:
        await nav.refresh(notice=notice)
    else:
        await show_sheet(rt, page, actor, occ_id, notice=notice)
