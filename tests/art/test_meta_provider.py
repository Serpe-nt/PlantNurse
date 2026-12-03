"""Acceptance 11: MetaProvider against recorded replies in the documented format.

The fixtures in tests/art/fixtures are built by hand from Meta's published reply shapes
(https://dev.meta.ai/docs/image-generation and .../error-handling, read 2026-12-03); nothing here
reaches the network.
"""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from plantnurse.art import constants as C
from plantnurse.art.provider import MetaProvider, ProviderError
from tests.art import images

FIXTURES = Path(__file__).parent / "fixtures"
KEY = "LLM_1234567890_sentinel-secret-value"
SIZE = (1024, 1280)


def fixture(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return data


class Recorder:
    """A MockTransport handler that records requests and plays a script of replies."""

    def __init__(self, *replies: Callable[[], httpx.Response] | httpx.Response) -> None:
        self.requests: list[httpx.Request] = []
        self._replies = list(replies)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        reply = self._replies.pop(0) if len(self._replies) > 1 else self._replies[0]
        return reply() if callable(reply) else reply

    @property
    def body(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self.requests[-1].content)
        return loaded


def provider(handler: Recorder) -> tuple[MetaProvider, list[float]]:
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    return MetaProvider(KEY, transport=httpx.MockTransport(handler), sleep=sleep), sleeps


def ok() -> httpx.Response:
    return httpx.Response(200, json=fixture("generations_ok.json"))


async def test_generation_request_has_the_documented_shape() -> None:
    handler = Recorder(ok())
    meta, _ = provider(handler)
    data = await meta.generate("a prompt", SIZE)
    (request,) = handler.requests
    assert request.method == "POST"
    assert str(request.url) == "https://api.meta.ai/v1/images/generations"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["User-Agent"] == C.CLIENT_NAME
    assert handler.body == {
        "model": "muse-image-1.0",
        "prompt": "a prompt",
        "n": 1,
        "size": "1024x1280",
        "output_format": "png",
    }
    assert data == base64.b64decode(fixture("generations_ok.json")["data"][0]["b64_json"])
    assert data.startswith(b"\x89PNG")


async def test_the_client_name_is_generic() -> None:
    lowered = C.CLIENT_NAME.lower()
    assert "plantnurse" not in lowered
    assert "@" not in C.CLIENT_NAME
    assert "http" not in lowered


async def test_a_reference_image_goes_to_the_edits_endpoint_as_a_data_url() -> None:
    handler = Recorder(ok())
    meta, _ = provider(handler)
    reference = images.good((32, 32), "anchor")
    await meta.generate("restyle", (1024, 1024), reference)
    assert str(handler.requests[0].url) == "https://api.meta.ai/v1/images/edits"
    (item,) = handler.body["images"]
    assert item == {"image_url": "data:image/png;base64," + base64.b64encode(reference).decode()}
    assert handler.body["size"] == "1024x1024"
    assert set(handler.body) == {"model", "prompt", "n", "size", "output_format", "images"}


async def test_an_unknown_reference_format_sends_nothing() -> None:
    handler = Recorder(ok())
    meta, _ = provider(handler)
    with pytest.raises(ProviderError):
        await meta.generate("x", SIZE, b"GIF89a....")
    assert handler.requests == []


async def test_429_is_retried_after_the_header_wait_then_succeeds() -> None:
    limited = httpx.Response(
        429, json=fixture("error_rate_limit.json"), headers={"Retry-After": "7"}
    )
    handler = Recorder(limited, ok())
    meta, sleeps = provider(handler)
    await meta.generate("x", SIZE)
    assert len(handler.requests) == 2
    assert sleeps == [7.0]


async def test_retry_after_is_capped_and_never_shorter_than_the_backoff() -> None:
    long_wait = httpx.Response(
        503, json=fixture("error_unavailable.json"), headers={"Retry-After": "3600"}
    )
    short_wait = httpx.Response(
        503, json=fixture("error_unavailable.json"), headers={"Retry-After": "0"}
    )
    handler = Recorder(long_wait, short_wait, ok())
    meta, sleeps = provider(handler)
    await meta.generate("x", SIZE)
    assert sleeps == [C.RETRY_AFTER_CAP_S, C.BACKOFF_BASE_S * 2]


async def test_5xx_gives_up_after_three_retries() -> None:
    handler = Recorder(httpx.Response(503, json=fixture("error_unavailable.json")))
    meta, sleeps = provider(handler)
    with pytest.raises(ProviderError) as caught:
        await meta.generate("x", SIZE)
    assert len(handler.requests) == 1 + C.MAX_RETRIES
    assert sleeps == [2.0, 4.0, 8.0]
    assert str(caught.value) == "HTTP 503 server_error service_overloaded"


async def test_connection_errors_and_timeouts_are_retried() -> None:
    calls: list[int] = []

    def flaky(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("refused", request=request)
        if len(calls) == 2:
            raise httpx.ReadTimeout("slow", request=request)
        return ok()

    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)

    meta = MetaProvider(KEY, transport=httpx.MockTransport(flaky), sleep=sleep)
    assert await meta.generate("x", SIZE)
    assert len(calls) == 3
    assert sleeps == [2.0, 4.0]


async def test_a_client_error_is_not_retried_and_its_message_is_not_copied() -> None:
    reply = httpx.Response(400, json=fixture("error_content_policy.json"))
    handler = Recorder(reply)
    meta, sleeps = provider(handler)
    with pytest.raises(ProviderError) as caught:
        await meta.generate("x", SIZE)
    assert len(handler.requests) == 1
    assert sleeps == []
    assert str(caught.value) == "HTTP 400 invalid_request_error content_policy_violation"
    assert "blocked" not in str(caught.value)


async def test_an_auth_failure_is_not_retried_and_never_shows_the_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    handler = Recorder(httpx.Response(401, json=fixture("error_auth.json")))
    meta, _ = provider(handler)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderError) as caught:
        await meta.generate("x", SIZE)
    assert len(handler.requests) == 1
    assert KEY not in str(caught.value)
    assert KEY not in repr(meta._key)
    assert KEY not in caplog.text


async def test_exhausted_retries_log_without_the_key(caplog: pytest.LogCaptureFixture) -> None:
    handler = Recorder(httpx.Response(500, json=fixture("error_unavailable.json")))
    meta, _ = provider(handler)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderError):
        await meta.generate("x", SIZE)
    assert KEY not in caplog.text


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json=fixture("generations_no_image.json")),
        httpx.Response(200, json=fixture("generations_bad_base64.json")),
        httpx.Response(200, json=["a", "list"]),
    ],
)
async def test_a_reply_without_a_usable_image_is_an_error(reply: httpx.Response) -> None:
    meta, _ = provider(Recorder(reply))
    with pytest.raises(ProviderError):
        await meta.generate("x", SIZE)
