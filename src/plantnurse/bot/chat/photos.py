"""A photo sent while a plant is active: offer Diagnose or Ask about this photo (brief step 7)."""

from __future__ import annotations

import hashlib
import io
import logging
from typing import Any

from aiogram.exceptions import TelegramAPIError
from aiogram.methods import GetFile
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.chat.callbacks import PhotoCb
from plantnurse.bot.chat.constants import (
    ASK_PHOTO_LABEL,
    ASK_PHOTO_LINE,
    DIAGNOSE_LABEL,
    FILE_FAILED_LINE,
    MAX_DIAGNOSE_PHOTOS,
    NEW_PHOTO,
    NOT_A_PHOTO_LINE,
    ONE_PHOTO_LINE,
    PHOTO_OFFER_LINE,
    STALE_PHOTO_LINE,
    TRIAGE,
)
from plantnurse.bot.chat.routing import active_plant, answer_about
from plantnurse.bot.chat.store import ChatStore
from plantnurse.bot.ui.constants import GONE_LINE
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    PhotoBatch,
    TriageParams,
    View,
)
from plantnurse.domain.enums import PhotoSource
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId

logger = logging.getLogger(__name__)


def photo_part(message: Message) -> tuple[str, str] | None:
    """(file ID, file unique ID) of a photo message or an image document."""
    if message.photo:
        largest = message.photo[-1]
        return largest.file_id, largest.file_unique_id
    document = message.document
    if document is not None and (document.mime_type or "").startswith("image/"):
        return document.file_id, document.file_unique_id
    return None


def op_id(chat_id: int, message_id: int, unique_id: str) -> str:
    """A photo's operation ID: a repeated tap adds nothing (at most 64 characters, hashed if longer)."""
    raw = f"tg:{chat_id}:{message_id}:{unique_id}"
    return raw if len(raw) <= 64 else "tg:" + hashlib.sha256(raw.encode()).hexdigest()[:40]


def photo_fallback(store: ChatStore) -> Any:
    """The photo fallback entry (priority 10): takes a photo only while the member has an active plant."""

    async def handle(
        batch: PhotoBatch, *, actor: Actor, deps: BotDeps, out: TelegramOut, nav: Navigator
    ) -> bool:
        if actor.member_id is None:
            return False
        plant = await active_plant(store, deps, actor.member_id)
        current = await nav.current()
        if plant is None or (current is not None and current.name == NEW_PHOTO):
            return False  # T26's handlers take it
        parts = [
            {"f": found[0], "u": found[1], "m": m.message_id}
            for m in batch.messages
            if (found := photo_part(m)) is not None
        ]
        if not parts:
            return False
        ref = parts[0]["m"]
        await store.set_photo(
            actor.member_id,
            {
                "plant_id": int(plant.id),
                "ref": ref,
                "parts": parts,
                "caption": batch.caption or "",
                "at": deps.clock.now().isoformat(),
                "awaiting": False,
            },
        )
        rows = (
            (
                Button(
                    label=DIAGNOSE_LABEL,
                    intent=ButtonIntent.main,
                    callback_data=PhotoCb(act="dx", ref_id=ref).pack(),
                ),
                Button(label=ASK_PHOTO_LABEL, callback_data=PhotoCb(act="ask", ref_id=ref).pack()),
            ),
        )
        await out.send(
            batch.chat_id,
            View(text=PHOTO_OFFER_LINE.format(name=esc(plant.nickname)), rows=rows),
        )
        return True

    return handle


class PhotoUnavailable(Exception):
    """Telegram would not hand over the file (for example, it is too large)."""


async def _attach(
    query: CallbackQuery,
    deps: BotDeps,
    out: TelegramOut,
    actor: Actor,
    plant_id: PlantId,
    parts: list[dict[str, Any]],
    source: PhotoSource,
) -> list[AttachmentId]:
    """Download the photos and put them on the plant through Photos (a repeated tap adds nothing)."""
    chat_id = query.from_user.id
    ids: list[AttachmentId] = []
    for part in parts:
        buffer = io.BytesIO()
        try:
            info = await out.call(chat_id, GetFile(file_id=part["f"]))
            assert info.file_path is not None and query.bot is not None
            await query.bot.download_file(info.file_path, destination=buffer)
        except TelegramAPIError as exc:
            logger.info("photo not fetched", extra={"error_type": type(exc).__name__})
            raise PhotoUnavailable from exc
        attachment = await deps.photos.add(
            actor,
            plant_id,
            buffer.getvalue(),
            source=source,
            operation_id=op_id(chat_id, part["m"], part["u"]),
        )
        ids.append(attachment.id)
    return ids


def failure_line(exc: Exception) -> str:
    return NOT_A_PHOTO_LINE if isinstance(exc, ValidationFailed) else FILE_FAILED_LINE


async def on_photo_choice(
    query: CallbackQuery,
    cb: PhotoCb,
    *,
    actor: Actor,
    deps: BotDeps,
    out: TelegramOut,
    nav: Navigator,
    store: ChatStore,
) -> None:
    """Diagnose opens T26's triage with the photo attached; Ask sends it with the question."""
    assert query.message is not None and actor.member_id is not None
    chat_id, offer_id = query.from_user.id, query.message.message_id
    stash = await store.photo(actor.member_id)
    if stash is None or stash.get("ref") != cb.ref_id:
        await out.edit(chat_id, offer_id, View(text=STALE_PHOTO_LINE))
        return
    plant_id = PlantId(int(stash["plant_id"]))
    try:
        plant = await deps.inventory.plant(plant_id)
    except NotFound:
        await store.clear_photo(actor.member_id)
        await out.edit(chat_id, offer_id, View(text=GONE_LINE))
        return
    name = esc(plant.nickname)
    parts: list[dict[str, Any]] = stash["parts"]
    if cb.act == "dx":
        try:
            ids = await _attach(
                query,
                deps,
                out,
                actor,
                plant_id,
                parts[:MAX_DIAGNOSE_PHOTOS],
                PhotoSource.diagnosis,
            )
        except (ValidationFailed, PhotoUnavailable) as exc:
            await out.edit(chat_id, offer_id, View(text=failure_line(exc)))
            return
        await store.clear_photo(actor.member_id)
        await out.edit(chat_id, offer_id, View(text=f"🩺 Diagnosing the {name} with your photo."))
        if nav.has_screen(TRIAGE):
            await nav.open(TRIAGE, TriageParams(plant_id=plant_id, photo_id=ids[0]))
        return
    try:
        ids = await _attach(query, deps, out, actor, plant_id, parts[:1], PhotoSource.chat)
    except (ValidationFailed, PhotoUnavailable) as exc:
        await out.edit(chat_id, offer_id, View(text=failure_line(exc)))
        return
    extra = f"\n{ONE_PHOTO_LINE}" if len(parts) > 1 else ""
    caption = str(stash.get("caption") or "")
    if not caption:  # the next text is the question
        await store.set_photo(
            actor.member_id, {**stash, "attachment_id": int(ids[0]), "awaiting": True}
        )
        await out.edit(chat_id, offer_id, View(text=ASK_PHOTO_LINE + extra))
        return
    await store.clear_photo(actor.member_id)
    await out.edit(
        chat_id, offer_id, View(text=f"💬 Asking about your photo of the {name}.{extra}")
    )
    await answer_about(
        deps=deps,
        out=out,
        store=store,
        actor=actor,
        chat_id=chat_id,
        plant_id=plant_id,
        text=caption,
        attachment_id=ids[0],
    )
