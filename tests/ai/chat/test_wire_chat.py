"""Acceptance 3 and 20: wire snapshots of the real chat (turns 1 and 2), general_chat, guard_check, router and
summarise requests (the real SDK over a mock transport), the schema walk on the real schemas, and the cache
markers matching the route table.
To update on purpose: UPDATE_AI_SNAPSHOTS=1 pytest tests/ai/chat/test_wire_chat.py"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from plantnurse.ai.fake_client import WireLog
from plantnurse.ai.gateway import DIAGNOSTICS_BETA, FALLBACK_BETA
from plantnurse.ai.routes import ROUTES
from plantnurse.ai.schemas import chat as schema
from plantnurse.ai.structured import check_schema
from plantnurse.domain.ai import RouteRequest
from plantnurse.domain.enums import CachePolicy, ReadingLevel, Route
from plantnurse.domain.ids import MemberId
from tests.ai.chat.conftest import HELPER, Rig, markers
from tests.fakes.claude_client import route_of

SNAPSHOTS = Path(__file__).parent / "snapshots"
FORBIDDEN = (
    "temperature",
    "top_p",
    "top_k",
    "tools",
    "tool_choice",
    "stop_sequences",
    "metadata",
    "speed",
)


def check(name: str, log: WireLog, route: str, nth: int = 0) -> dict[str, Any]:
    """The nth request of that route, compared with its stored snapshot."""
    found = [r for r in log.requests if route_of(r.json()) == route]
    request = found[nth]
    body = request.json()
    actual = {"path": request.path, "betas": list(request.betas), "body": body}
    text = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path = SNAPSHOTS / f"wire_{name}.json"
    if os.environ.get("UPDATE_AI_SNAPSHOTS"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no snapshot for {name}: run with UPDATE_AI_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")
    return body


def common(body: dict[str, Any], route: Route) -> None:
    spec = ROUTES[route]
    assert body["model"] == spec.model == "claude-sonnet-5-5"
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == spec.effort.value == "low"
    assert body["max_tokens"] == spec.max_tokens
    assert body["fallbacks"] == "default"
    assert all(key not in body for key in FORBIDDEN)
    assert body["messages"][-1]["role"] != "assistant"  # no prefill
    assert [b["text"].splitlines()[0] for b in body["system"][1:]] == [f"# route: {route.value}"]
    assert len(body["system"]) == 2


async def test_chat_wire_snapshots_for_turns_one_and_two(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    await rig.services.notes.add(rig.admin, plant, "moved it last week", source="card")
    await rig.final(HELPER, plant, "Why are the lower leaves yellow?")
    await rig.reading(
        plant, ReadingLevel.dry
    )  # a change between the turns: a system message follows
    await rig.final(HELPER, plant, "And should I move it?")
    one = check("chat_turn1", log, "chat", 0)
    two = check("chat_turn2", log, "chat", 1)
    spec = ROUTES[Route.chat]
    assert spec.cache_policy is CachePolicy.system_1h_tail_1h
    for body, previous in ((one, None), (two, "msg_wire_0001")):
        common(body, Route.chat)
        assert body["stream"] is True and "format" not in body["output_config"]
        assert markers(body) == 2 and markers(body["messages"]) == 0
        assert body["system"][1]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert body["cache_control"] == {"type": "ephemeral", "ttl": "1h"}
        assert "cache_control" not in body["system"][0]
        assert body["diagnostics"] == {"previous_message_id": previous}
    assert [r.betas for r in log.requests[:1]] == [(FALLBACK_BETA, DIAGNOSTICS_BETA)]
    assert [m["role"] for m in one["messages"]] == ["user", "system"]
    assert [m["role"] for m in two["messages"]] == ["user", "system", "assistant", "user", "system"]


async def test_general_chat_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    await rig.final(HELPER, None, "How do I repot a succulent?")
    body = check("general_chat", log, "general_chat")
    common(body, Route.general_chat)
    assert body["stream"] is True and markers(body) == 2
    assert [m["role"] for m in body["messages"]] == ["user", "system"]
    assert not any("Guarded" in str(m) for m in body["messages"])
    assert body["diagnostics"] == {"previous_message_id": None}


async def test_guard_check_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern")
    await rig.hold(plant, "water")
    await rig.final(HELPER, plant, "Should I water it?")
    body = check("guard_check", log, "guard_check")
    common(body, Route.guard_check)
    assert "stream" not in body and "diagnostics" not in body and "cache_control" not in body
    assert ROUTES[Route.guard_check].cache_policy is CachePolicy.system_5m
    assert markers(body) == 1 and body["system"][1]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["format"]["schema"] == schema.wire("guard_check")[0]


async def test_router_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    await rig.plant("Basil", species_key="ocimum basilicum", room="Kitchen")
    await rig.plant("Fern", room="Hallway")
    await rig.router.route(
        RouteRequest(
            member_id=MemberId(2), text="the one by the window", active_plant_id=None, reply=None
        )
    )
    body = check("router", log, "router")
    common(body, Route.router)
    assert ROUTES[Route.router].cache_policy is CachePolicy.none
    assert markers(body) == 0 and "stream" not in body
    assert body["output_config"]["format"]["schema"] == schema.wire("router")[0]


async def test_summarise_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern")
    await rig.final(HELPER, plant, "I repotted it yesterday")
    await rig.idle()
    body = check("summarise", log, "summarise")
    common(body, Route.summarise)
    assert ROUTES[Route.summarise].cache_policy is CachePolicy.none
    assert markers(body) == 0 and "stream" not in body
    assert body["output_config"]["format"]["schema"] == schema.wire("summarise")[0]
    assert [m["role"] for m in body["messages"]] == ["user"]


@pytest.mark.parametrize("route", ["guard_check", "router", "summarise"])
def test_the_real_schemas_carry_no_limits(route: str) -> None:
    wire, digest = schema.wire(route)
    check_schema(wire)  # raises on a length, size or range limit or a recursion
    assert len(digest) == 64
    blob = json.dumps(wire)
    for word in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "pattern"):
        assert word not in blob


def test_the_route_table_matches_what_the_tests_assume() -> None:
    assert {r: ROUTES[r].cache_policy for r in (Route.chat, Route.general_chat)} == {
        Route.chat: CachePolicy.system_1h_tail_1h,
        Route.general_chat: CachePolicy.system_1h_tail_1h,
    }
    assert [ROUTES[r].cache_policy for r in (Route.guard_check, Route.router, Route.summarise)] == [
        CachePolicy.system_5m, CachePolicy.none, CachePolicy.none,
    ]  # fmt: skip
