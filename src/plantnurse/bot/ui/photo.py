"""A photo reference that can recover from a rejected stored file ID (bot-framework.md 9.2 rule 10)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from plantnurse.domain.bot_framework import PhotoRef


class StoredPhotoRef(PhotoRef):
    """A stored file ID plus what to do when Telegram rejects it.

    `forget` clears the stored ID (Render.forget_file_id, or ArtLibrary.set_file_id(asset_id, None));
    `reload` returns a PhotoRef with `data` and its `remember`, so the sender uploads the file again.
    """

    forget: Callable[[], Awaitable[None]] | None = None
    reload: Callable[[], PhotoRef] | None = None
