"""The development bypass (web-api.md section 4): a fixed admin without initData, never in production."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from plantnurse.config import Settings
from plantnurse.web.constants import FORWARDING_HEADERS, LOOPBACK_PEERS


def check_startup(settings: Settings) -> None:
    """Refuse to start with the bypass on outside ENV=dev."""
    if settings.web_dev_bypass and settings.env != "dev":
        raise RuntimeError("WEB_DEV_BYPASS requires ENV=dev")


def bypass_admits(settings: Settings, scope: Mapping[str, Any]) -> bool:
    """True only for ENV=dev with the setting on, a loopback ASGI peer, no proxy header and no credential.

    The raw scope headers are checked because proxy-header middleware can rewrite the peer."""
    if settings.env != "dev" or not settings.web_dev_bypass:
        return False
    client = scope.get("client")
    if not client or client[0] not in LOOPBACK_PEERS:
        return False
    names = {bytes(name).lower().decode("latin-1") for name, _ in scope.get("headers", ())}
    return "authorization" not in names and names.isdisjoint(FORWARDING_HEADERS)
