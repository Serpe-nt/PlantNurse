"""Stored images as photo references: a stored Telegram file ID when there is one, else the file (bot-framework.md 9.2)."""

from __future__ import annotations

from functools import partial

from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.photo import StoredPhotoRef
from plantnurse.domain.art import ArtImage
from plantnurse.domain.bot_framework import BotDeps, PhotoRef
from plantnurse.domain.ids import AssetKey
from plantnurse.domain.render import RenderResult


def render_photo(deps: BotDeps, result: RenderResult) -> PhotoRef:
    """A rendered image: the stored file ID once the bot uploaded it, otherwise the file, remembered after upload."""

    def upload() -> PhotoRef:
        return PhotoRef(
            data=result.path.read_bytes(),
            filename=result.path.name,
            remember=partial(deps.render.set_file_id, result.key),
        )

    if result.telegram_file_id:  # a rejected ID is forgotten and the file uploaded once more
        return StoredPhotoRef(
            file_id=result.telegram_file_id,
            forget=partial(deps.render.forget_file_id, result.key),
            reload=upload,
        )
    return upload()


def art_ref(deps: BotDeps, image: ArtImage) -> PhotoRef:
    """An approved art image, the same way."""

    def upload() -> PhotoRef:
        return PhotoRef(
            data=image.path.read_bytes(),
            filename=image.path.name,
            remember=partial(deps.art.set_file_id, image.asset_id),
        )

    if image.telegram_file_id:
        return StoredPhotoRef(
            file_id=image.telegram_file_id,
            forget=partial(deps.art.set_file_id, image.asset_id, None),
            reload=upload,
        )
    return upload()


async def art_photo(deps: BotDeps, key: str) -> PhotoRef | None:
    """The approved illustration of an asset key, or None (art off, not approved, file missing)."""

    async def find() -> PhotoRef | None:
        image = await deps.art.get(AssetKey(key))
        return None if image is None else art_ref(deps, image)

    return await soft_call("art", key, find, None)
