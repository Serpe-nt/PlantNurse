"""One ASGI middleware for the whole application (web-api.md section 5).

It sets the security and cache headers on every response, including errors, /healthz and the dev
fault hook, and answers an unhandled exception with a plain 500 so even that response carries them."""

from __future__ import annotations

import logging
import re
from collections.abc import MutableMapping
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from plantnurse.web.constants import CSP, IMMUTABLE_CACHE, NO_STORE
from plantnurse.web.errors import internal_error

logger = logging.getLogger(__name__)

# Whatever a handler set under these names is replaced or removed (no cookies, no CORS, no framing ban).
_OURS = {
    b"content-security-policy",
    b"x-content-type-options",
    b"referrer-policy",
    b"x-frame-options",
    b"cache-control",
    b"set-cookie",
}
_CORS = re.compile(rb"^access-control-")


def cache_control(path: str, status: int) -> str:
    if path.startswith("/app/assets/") and status == 200:
        return IMMUTABLE_CACHE
    return NO_STORE


class HeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = [
                    (k, v)
                    for k, v in message.get("headers", [])
                    if k.lower() not in _OURS and not _CORS.match(k.lower())
                ]
                headers += [
                    (b"content-security-policy", CSP.encode()),
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cache-control", cache_control(scope["path"], message["status"]).encode()),
                ]
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        except Exception as exc:
            if started:
                raise
            state: MutableMapping[str, Any] = scope.get("state") or {}
            route = getattr(scope.get("route"), "path", None)
            logger.error(
                "unhandled error",
                exc_info=True,  # the formatter keeps only the type and frames, never the message
                extra={
                    "error_type": type(exc).__name__,
                    "route": route,
                    "member_id": state.get("member_id"),
                },
            )
            await internal_error()(scope, receive, send_with_headers)
