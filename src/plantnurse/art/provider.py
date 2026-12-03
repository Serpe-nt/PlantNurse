"""Image providers: Meta over httpx, and a null provider that never touches the network.

Meta Model API, as documented on 2026-12-03 (https://dev.meta.ai/docs/image-generation):
POST {META_BASE_URL}/images/generations with a JSON body {model, prompt, n, size, output_format},
`Authorization: Bearer <key>`. `size` ("WxH") sets the aspect ratio only; the generator renders at its
own resolution. The reply is {created, data: [{b64_json}], output_format, background, usage}. A reference
image goes to POST /images/edits as {model, prompt, images: [{image_url: <data URL>}], n, size, output_format}.
Errors use {error: {message, type, param, code}}. The error message is never copied into ours: it may echo
the prompt, and nothing here ever holds the key beyond the request header.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from plantnurse.art import constants as C

logger = logging.getLogger(__name__)

type Sleep = Callable[[float], Awaitable[None]]


class ProviderError(Exception):
    """The provider produced no image. The message names a status or an error type, never a key."""


class ArtProvider(Protocol):
    async def generate(
        self, prompt: str, size: tuple[int, int], reference: bytes | None = None
    ) -> bytes: ...


class NullProvider:
    """Bound when no Meta key is configured: raises at once and makes no request."""

    async def generate(
        self, prompt: str, size: tuple[int, int], reference: bytes | None = None
    ) -> bytes:
        raise ProviderError("no Meta key is configured")

    async def aclose(self) -> None:
        return None


def _data_url(image: bytes) -> str:
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif image.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise ProviderError("the reference image is not PNG, JPEG or WebP")
    return f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"


def _retry_after(response: httpx.Response) -> float:
    try:
        return max(0.0, float(response.headers.get("Retry-After", "0")))
    except ValueError:  # an HTTP date: fall back to our own backoff
        return 0.0


def _describe(response: httpx.Response) -> str:
    """Status, error type and code of a failed reply; never its message."""
    parts = [f"HTTP {response.status_code}"]
    try:
        error = response.json().get("error")
    except (ValueError, AttributeError):
        error = None
    if isinstance(error, dict):
        parts += [str(error[k]) for k in ("type", "code") if isinstance(error.get(k), str)]
    return " ".join(parts)


def _image_from(payload: Any) -> bytes:
    data = payload.get("data") if isinstance(payload, dict) else None
    first = data[0] if isinstance(data, list) and data else None
    encoded = first.get("b64_json") if isinstance(first, dict) else None
    if not isinstance(encoded, str):
        raise ProviderError("the reply holds no image")
    try:
        return base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ProviderError("the image in the reply is not valid base64") from None


class MetaProvider:
    """Muse Image over the Meta Model API. Retries connection errors, timeouts, 429 and 5xx."""

    def __init__(
        self,
        api_key: str | SecretStr,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
        base_url: str = C.META_BASE_URL,
    ) -> None:
        self._key = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            transport=transport,
            base_url=base_url,
            headers={"User-Agent": C.CLIENT_NAME},
            timeout=httpx.Timeout(
                connect=C.CONNECT_TIMEOUT_S,
                read=C.READ_TIMEOUT_S,
                write=C.READ_TIMEOUT_S,
                pool=C.CONNECT_TIMEOUT_S,
            ),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def generate(
        self, prompt: str, size: tuple[int, int], reference: bytes | None = None
    ) -> bytes:
        body: dict[str, Any] = {
            "model": C.META_MODEL_ID,
            "prompt": prompt,
            "n": 1,
            "size": f"{size[0]}x{size[1]}",
            "output_format": C.OUTPUT_FORMAT,
        }
        path = C.META_GENERATIONS_PATH
        if reference is not None:
            body["images"] = [{"image_url": _data_url(reference)}]
            path = C.META_EDITS_PATH
        return _image_from(await self._post(path, body))

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        failure = "no attempt"
        wait = 0.0
        for attempt in range(C.MAX_RETRIES + 1):
            if attempt:
                await self._sleep(wait)
            try:
                response = await self._http.post(
                    path,
                    json=body,
                    headers={"Authorization": f"Bearer {self._key.get_secret_value()}"},
                )
            except httpx.TransportError as exc:  # timeouts and connection errors
                failure = type(exc).__name__
                wait = C.BACKOFF_BASE_S * 2**attempt
                continue
            if response.status_code == 429 or response.status_code >= 500:
                failure = _describe(response)
                wait = min(
                    max(C.BACKOFF_BASE_S * 2**attempt, _retry_after(response)), C.RETRY_AFTER_CAP_S
                )
                continue
            if response.status_code != 200:
                raise ProviderError(_describe(response))
            try:
                return response.json()
            except ValueError:
                raise ProviderError("the reply is not JSON") from None
        logger.warning("meta image request failed", extra={"failure": failure})
        raise ProviderError(failure)
