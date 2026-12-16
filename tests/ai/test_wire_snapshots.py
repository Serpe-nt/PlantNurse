"""Acceptance 2, 3, 5 and 6: what the real SDK puts on the wire, for every route.

The requests go through the real `AsyncAnthropic` client over a mock transport (ai/fake_client.py), so the
bytes are the SDK's own. To update a snapshot on purpose: UPDATE_AI_SNAPSHOTS=1 pytest tests/ai/test_wire_snapshots.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from plantnurse.ai.fake_client import WireLog, wire_client
from plantnurse.ai.gateway import DIAGNOSTICS_BETA, FALLBACK_BETA, BatchItem, Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.routes import ROUTES
from plantnurse.clock import ManualClock
from plantnurse.domain.enums import CachePolicy, Route
from tests.ai import stubs

SNAPSHOTS = Path(__file__).parent / "snapshots"
TOP_LEVEL = {
    "model",
    "max_tokens",
    "system",
    "messages",
    "thinking",
    "output_config",
    "stream",
    "cache_control",
    "fallbacks",
    "diagnostics",
}
FORBIDDEN = {"temperature", "top_p", "top_k", "tools", "tool_choice", "stop_sequences", "speed"}


@pytest.fixture
def wired(ledger: Ledger, manual_clock: ManualClock) -> tuple[Gateway, WireLog]:
    client, log = wire_client(stubs.reply)
    return Gateway(client, ledger, manual_clock), log


async def send(gateway: Gateway, route: Route) -> None:
    result = await gateway.run(route, stubs.parts(route), binding=stubs.binding(route))
    assert result.ok


def count_markers(node: Any) -> int:
    if isinstance(node, dict):
        return int("cache_control" in node) + sum(count_markers(v) for v in node.values())
    if isinstance(node, list):
        return sum(count_markers(v) for v in node)
    return 0


@pytest.mark.parametrize("route", list(Route))
async def test_wire_snapshot(wired: tuple[Gateway, WireLog], route: Route) -> None:
    gateway, log = wired
    await send(gateway, route)
    (request,) = log.requests
    actual = {"path": request.path, "betas": list(request.betas), "body": request.json()}
    path = SNAPSHOTS / f"wire_{route.value}.json"
    text = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if os.environ.get("UPDATE_AI_SNAPSHOTS"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no snapshot for {route.value}: run with UPDATE_AI_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")


@pytest.mark.parametrize("route", list(Route))
async def test_markers_parameters_and_betas_on_the_wire(
    wired: tuple[Gateway, WireLog], route: Route
) -> None:
    gateway, log = wired
    await send(gateway, route)
    (request,) = log.requests
    body, spec = request.json(), ROUTES[route]

    # markers (acceptance 3)
    policy = spec.cache_policy
    if policy is CachePolicy.none:
        assert count_markers(body) == 0
    elif policy is CachePolicy.system_5m:
        assert count_markers(body) == 1 and "cache_control" not in body
        assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    else:
        assert count_markers(body) == 2
        assert body["system"][-1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert body["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    # parameters (acceptance 5)
    assert set(body) <= TOP_LEVEL and not FORBIDDEN & set(body)
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == spec.effort.value
    assert ("format" in body["output_config"]) == (spec.output == "structured")
    assert "budget_tokens" not in json.dumps(body) and body["messages"][-1]["role"] != "assistant"
    assert body["model"] == spec.model and body["max_tokens"] == spec.max_tokens
    assert body.get("stream", False) == spec.streamed

    # fallbacks and betas (acceptance 6); translate runs on a model with no server-side fallback
    chat = route in (Route.chat, Route.general_chat)
    if route is Route.translate:
        assert "fallbacks" not in body and request.betas == ()
    else:
        assert body["fallbacks"] == "default"
        assert request.betas == ((FALLBACK_BETA, DIAGNOSTICS_BETA) if chat else (FALLBACK_BETA,))
    assert ("diagnostics" in body) == chat


async def test_a_batch_request_carries_no_fallbacks_beta_or_stream(
    wired: tuple[Gateway, WireLog],
) -> None:
    gateway, log = wired
    route = Route.weekly_review
    item = BatchItem("wr-12-2026W49", stubs.parts(route), stubs.binding(route))
    assert await gateway.submit_batch(route, [item]) == "msgbatch_wire_0001"
    (request,) = log.requests
    assert request.path.endswith("/messages/batches")
    assert not any("server-side-fallback" in beta for beta in request.betas)
    (entry,) = request.json()["requests"]
    params = entry["params"]
    assert entry["custom_id"] == "wr-12-2026W49"
    assert not {"fallbacks", "stream", "diagnostics", "betas"} & set(params)
    assert params["output_config"]["effort"] == "medium" and params["thinking"] == {
        "type": "adaptive"
    }
    assert count_markers(params) == 1  # the same marker the direct request would carry


async def test_serialisation_is_deterministic(wired: tuple[Gateway, WireLog]) -> None:
    gateway, log = wired
    await send(gateway, Route.diagnose)
    await send(gateway, Route.diagnose)
    assert log.requests[0].body == log.requests[1].body


async def test_images_go_out_as_the_exact_bytes(wired: tuple[Gateway, WireLog]) -> None:
    import base64

    gateway, log = wired
    await send(gateway, Route.diagnose)
    block = log.requests[0].json()["messages"][0]["content"][1]
    assert base64.b64decode(block["source"]["data"]) == stubs.PNG
