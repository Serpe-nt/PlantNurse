"""The doctor's key check: pass, fail and the key never in the reason."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from plantnurse.art.probe import check_meta_key

KEY = "LLM_999_sentinel-secret-value"
MODELS = json.loads((Path(__file__).parent / "fixtures" / "models_ok.json").read_text())


async def run(handler: httpx.MockTransport) -> tuple[str, str]:
    async with httpx.AsyncClient(transport=handler) as client:
        return await check_meta_key(KEY, client)


async def test_a_good_key_passes_with_a_get_that_generates_nothing() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=MODELS)

    status, reason = await run(httpx.MockTransport(handler))
    assert status == "pass"
    (request,) = seen
    assert request.method == "GET"
    assert str(request.url) == "https://api.meta.ai/v1/models"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert not request.content
    assert KEY not in reason


async def test_a_rejected_key_fails_without_the_key_in_the_reason() -> None:
    status, reason = await run(httpx.MockTransport(lambda r: httpx.Response(401, json={})))
    assert status == "fail"
    assert "401" in reason
    assert KEY not in reason


async def test_a_dead_network_fails_without_the_key_in_the_reason() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    status, reason = await run(httpx.MockTransport(handler))
    assert status == "fail"
    assert KEY not in reason


async def test_an_odd_status_fails() -> None:
    status, reason = await run(httpx.MockTransport(lambda r: httpx.Response(500)))
    assert status == "fail"
    assert "500" in reason
