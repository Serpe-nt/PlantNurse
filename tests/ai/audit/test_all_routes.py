"""Acceptance 13: the audit of every route as wired, in one parametrised test: the assembled request against its
snapshot, the schema walk (no length or range limits), the cache markers, the parameters and the layout.

The twelve routes of `Route` are driven through their real feature code on the fake client (the brief says
eleven; the contract lists twelve). To update a snapshot on purpose: UPDATE_AI_SNAPSHOTS=1 pytest tests/ai/audit
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from plantnurse.ai.layout import latest_prompt, load_prompt
from plantnurse.ai.routes import PROMPT_SHARED, ROUTES
from plantnurse.domain.enums import CachePolicy, Route
from tests.ai.audit.blocks import masked, split
from tests.ai.audit.drivers import DRIVERS, request_of
from tests.ai.reference.harness import Harness

SNAPSHOTS = Path(__file__).parent / "snapshots"
LIMIT_KEYS = {
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "minItems",
    "maxItems",
    "minProperties",
    "maxProperties",
}
FORBIDDEN = {"temperature", "top_p", "top_k", "tools", "tool_choice", "stop_sequences", "speed"}


def markers(node: Any) -> list[dict[str, Any]]:
    """Every cache_control object in the body, in order."""
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if "cache_control" in node:
            found.append(node["cache_control"])
        for value in node.values():
            found += markers(value)
    elif isinstance(node, list):
        for value in node:
            found += markers(value)
    return found


def limits_in(schema: Any, path: str = "") -> list[str]:
    """Where a schema carries a length or range limit (every key of LIMIT_KEYS, at any depth)."""
    out: list[str] = []
    if isinstance(schema, dict):
        out += [f"{path}/{k}" for k in schema if k in LIMIT_KEYS]
        for k, v in schema.items():
            out += limits_in(v, f"{path}/{k}")
    elif isinstance(schema, list):
        for i, v in enumerate(schema):
            out += limits_in(v, f"{path}[{i}]")
    return out


def test_the_driver_table_covers_every_route() -> None:
    assert set(DRIVERS) == set(Route) == set(ROUTES)


@pytest.mark.parametrize("route", list(Route))
async def test_the_route_as_wired(harness: Harness, route: Route) -> None:
    body = await request_of(harness, route)
    spec = ROUTES[route]

    # snapshot of the assembled request (image bytes masked)
    text = json.dumps(masked(body), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path = SNAPSHOTS / f"{route.value}.json"
    if os.environ.get("UPDATE_AI_SNAPSHOTS"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no snapshot for {route.value}: run with UPDATE_AI_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")

    # schema walk: structured routes carry a schema without limits; text routes carry none
    fmt = body["output_config"].get("format")
    if spec.output == "structured":
        assert fmt is not None and fmt["type"] == "json_schema"
        assert limits_in(fmt["schema"]) == []
    else:
        assert fmt is None

    # cache markers by policy
    found = markers(body)
    system_marker = body["system"][-1].get("cache_control")
    if spec.cache_policy is CachePolicy.none:
        assert found == []
    elif spec.cache_policy is CachePolicy.system_5m:
        assert found == [{"type": "ephemeral"}] and system_marker == {"type": "ephemeral"}
    else:
        assert found == [{"type": "ephemeral", "ttl": "1h"}] * 2
        assert system_marker == {"type": "ephemeral", "ttl": "1h"}
        assert body["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    # parameters: model, effort, adaptive thinking; nothing rejected; no prefill
    assert body["model"] == spec.model and body["max_tokens"] == spec.max_tokens
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == spec.effort.value
    assert not FORBIDDEN & set(body) and "budget_tokens" not in json.dumps(body)
    assert body["messages"][-1]["role"] != "assistant"

    # layout: system is A then R; B, S and the input are in the first user message; G follows it as a system
    # message; A, R and B hold nothing that changes from day to day
    blocks = split(body)
    assert blocks.a == load_prompt(PROMPT_SHARED).text
    assert blocks.r == latest_prompt(spec.prompt_name).text
    assert blocks.r.startswith(f"# route: {route.value}\n")
    assert body["messages"][0]["role"] == "user"
    if blocks.g is not None:
        assert body["messages"][1]["role"] == "system" and blocks.g.startswith("Today: ")
    for stable in (blocks.a, blocks.r, blocks.b or ""):
        assert "Today: " not in stable and "Guarded advice" not in stable
