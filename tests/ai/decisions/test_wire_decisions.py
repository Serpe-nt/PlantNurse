"""Acceptance 10: wire snapshots of the real daily_decision, photo_compare and weekly_review requests (direct and
the batch request body) with canned inputs (the real SDK over a mock transport), the schema-walk check on the
real schemas and the cache markers matching the route table. Image bytes come from Pillow, so each is masked to
its length in the snapshot; the byte-for-byte check against the stored copy is a separate assertion.
To update on purpose: UPDATE_AI_SNAPSHOTS=1 pytest tests/ai/decisions/test_wire_decisions.py"""

from __future__ import annotations

import base64
import json
import os
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from plantnurse.ai.fake_client import WireLog, wire_client
from plantnurse.ai.gateway import FALLBACK_BETA, Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.routes import ROUTES
from plantnurse.ai.schemas import decisions as schema
from plantnurse.ai.structured import check_schema
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import CompareOutput, DecisionOutput, DecisionProposal, WeeklyReviewOutput
from plantnurse.domain.enums import CachePolicy, ComparisonOutcome, PhotoSize, Route, ViewType
from plantnurse.state import StateHandle
from tests.ai.decisions.conftest import Rig, review_output
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.factories_edges import compare_output, decision_output
from tests.fakes.plugin_core import FakeWorld

SNAPSHOTS = Path(__file__).parent / "snapshots"


def count_markers(node: Any) -> int:
    if isinstance(node, dict):
        return int("cache_control" in node) + sum(count_markers(v) for v in node.values())
    if isinstance(node, list):
        return sum(count_markers(v) for v in node)
    return 0


def reply(body: dict[str, Any]) -> str:
    route = body["system"][1]["text"].split("\n", 1)[0].removeprefix("# route:").strip()
    return {
        "daily_decision": decision_output().model_dump_json,
        "photo_compare": compare_output(ComparisonOutcome.better).model_dump_json,
        "weekly_review": review_output().model_dump_json,
    }[route]()


@pytest.fixture
async def wired(
    db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    ledger: Ledger,
    state: StateHandle,
) -> tuple[Rig, WireLog]:
    client, log = wire_client(reply)
    rig = await Rig(
        db,
        manual_clock,
        fake_services,
        FakeClaudeClient(),
        Gateway(client, ledger, manual_clock),
        state,
    ).start()
    return rig, log


def masked(body: dict[str, Any]) -> dict[str, Any]:
    """The request with each image's base64 replaced by its length (Pillow's bytes are not pinned)."""
    text = json.dumps(body)
    for block in body["messages"][0]["content"]:
        if block["type"] == "image":
            text = text.replace(
                block["source"]["data"],
                f"<image {len(base64.b64decode(block['source']['data']))} bytes>",
            )
    return json.loads(text)  # type: ignore[no-any-return]


def check(name: str, log: WireLog, index: int = 0) -> dict[str, Any]:
    request = log.requests[index]
    body = request.json()
    shown = (
        body
        if "requests" not in body
        else {**body, "requests": [{**r, "params": masked(r["params"])} for r in body["requests"]]}
    )
    actual = {
        "path": request.path,
        "betas": list(request.betas),
        "body": shown if "requests" in body else masked(body),
    }
    text = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path = SNAPSHOTS / f"wire_{name}.json"
    if os.environ.get("UPDATE_AI_SNAPSHOTS"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no snapshot for {name}: run with UPDATE_AI_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")
    return body


def assert_route_table(route: Route, body: dict[str, Any]) -> None:
    spec = ROUTES[route]
    assert spec.cache_policy is CachePolicy.system_5m
    assert count_markers(body) == 1 and "cache_control" not in body
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["system"][0]
    assert body["model"] == spec.model and body["thinking"] == {"type": "adaptive"}
    assert (
        body["output_config"]["effort"] == spec.effort.value
        and body["max_tokens"] == spec.max_tokens
    )
    assert "stream" not in body and body["messages"][-1]["role"] != "assistant"
    assert not {"temperature", "top_p", "top_k", "tools", "tool_choice"} & set(body)
    assert "budget_tokens" not in json.dumps(body)


async def test_daily_decision_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    await rig.services.notes.add(rig.admin, plant, "moved it last week", source="card")
    result = await rig.advisor.advise(await rig.evaluation_state(plant))
    assert isinstance(result, DecisionProposal)
    body = check("daily_decision", log)
    assert_route_table(Route.daily_decision, body)
    assert log.requests[0].betas == (FALLBACK_BETA,) and body["fallbacks"] == "default"
    assert [m["role"] for m in body["messages"]] == ["user", "system"]


async def test_photo_compare_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    earlier = await rig.photo(plant, ViewType.whole_plant, (10, 90, 30))
    rig.clock.advance(timedelta(days=7))
    later = await rig.photo(plant, ViewType.whole_plant, (60, 20, 80))
    result = await rig.comparer.compare(plant, later, earlier)
    assert result.outcome is ComparisonOutcome.better
    body = check("photo_compare", log)
    assert_route_table(Route.photo_compare, body)
    sent = [b for b in body["messages"][0]["content"] if b["type"] == "image"]
    stored = [await rig.services.photos.stored(a, PhotoSize.px1568) for a in (earlier, later)]
    assert [base64.b64decode(b["source"]["data"]) for b in sent] == [s.data for s in stored]
    assert [m["role"] for m in body["messages"]] == ["user"]


async def test_weekly_review_direct_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    await rig.reviewer.run(rig.clock.now())
    body = check("weekly_review", log)
    assert_route_table(Route.weekly_review, body)
    assert log.requests[0].betas == (FALLBACK_BETA,) and body["fallbacks"] == "default"
    assert [m["role"] for m in body["messages"]] == ["user", "system"] and plant


async def test_weekly_review_batch_request_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    await rig.plant("Fern", species_key="ficus lyrata")
    await rig.reviewer_in("batch").run(rig.clock.now())
    body = check("weekly_review_batch", log)
    (item,) = body["requests"]
    assert item["custom_id"].startswith("wr-") and log.requests[0].path.endswith(
        "/messages/batches"
    )
    assert not any("server-side-fallback" in b for b in log.requests[0].betas)
    params = item["params"]
    assert not {"fallbacks", "stream", "diagnostics"} & set(params)
    assert count_markers(params) == 1 and params["system"][-1]["cache_control"] == {
        "type": "ephemeral"
    }


@pytest.mark.parametrize("model", [DecisionOutput, CompareOutput, WeeklyReviewOutput])
def test_the_real_schemas_carry_no_limits(model: Any) -> None:
    wire, digest = schema.wire(model)
    check_schema(wire)  # raises on a length, size or range limit or a recursive reference
    assert len(digest) == 64
    blob = json.dumps(wire)
    for word in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "pattern"):
        assert word not in blob
