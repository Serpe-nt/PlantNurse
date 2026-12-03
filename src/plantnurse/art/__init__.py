"""Art (T43): generated decorative images, approved by the admin one by one, reused for good.

Provides `ArtLibrary`. `register` binds the Meta provider when a key is configured, else the null
provider, which never makes a request. No jobs and no subscribers; the only event is
`art_asset_decided`, written by approve and reject. A generated image never carries text or data;
nothing is used before the admin approves it (see `plantnurse.art.imagecheck` for what the automatic
check cannot see).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from plantnurse.art.provider import ArtProvider, MetaProvider, NullProvider
from plantnurse.art.service import ArtService
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.services import Household, Inventory

if TYPE_CHECKING:
    from plantnurse.container import Container

__all__ = ["ArtService", "register"]


def register(container: Container) -> None:
    """Bind ArtLibrary and the provider chosen by configuration (a key means Meta, none means null)."""
    settings = container.settings
    key = settings.meta_api_key
    provider: ArtProvider = MetaProvider(key) if key is not None else NullProvider()
    service = ArtService(
        db=container.db,
        clock=container.clock,
        data_dir=settings.data_dir,
        art_dir=settings.art_dir,
        provider=provider,
        household=lambda: container.get(Household),
        inventory=lambda: container.get(Inventory),
        has_key=lambda: settings.has_meta_key,
    )
    container.provide(ArtLibrary, service)
    if isinstance(provider, MetaProvider):
        container.on_shutdown(provider.aclose)
