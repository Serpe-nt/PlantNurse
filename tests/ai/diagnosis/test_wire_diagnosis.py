"""Acceptance 14: wire snapshots of the real diagnose and rescue_plan requests (rescue and second opinion)
with canned inputs (the real SDK over a mock transport), the schema-walk check on the real schemas and the
cache markers matching the route table. Image bytes come from Pillow, so each is masked to its length in
the snapshot; the byte-for-byte check against the stored copy is a separate assertion.
To update on purpose: UPDATE_AI_SNAPSHOTS=1 pytest tests/ai/diagnosis/test_wire_diagnosis.py"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import pytest

from plantnurse.ai.fake_client import WireLog, wire_client
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.routes import ROUTES
from plantnurse.ai.schemas import diagnose as diagnose_schema
from plantnurse.ai.schemas import rescue as rescue_schema
from plantnurse.ai.structured import check_schema
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import (
    DiagnosisRequest,
    DiagnosisResult,
    RescuePlanResult,
    SecondOpinionResult,
)
from plantnurse.domain.enums import CachePolicy, PhotoSize, Route, SecondOpinionReason, SymptomKind
from plantnurse.domain.ids import ProtocolId
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.ai_routes import ADMIN, HELPER
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.factories_edges import diagnose_output, rescue_output, second_opinion_output
from tests.fakes.plugin_core import FakeWorld

SNAPSHOTS = Path(__file__).parent / "snapshots"


def count_markers(node: Any) -> int:
    if isinstance(node, dict):
        return int("cache_control" in node) + sum(count_markers(v) for v in node.values())
    if isinstance(node, list):
        return sum(count_markers(v) for v in node)
    return 0


def reply(body: dict[str, Any]) -> str:
    text = body["messages"][0]["content"][-1]["text"]
    if text.startswith("INPUT KIND: second_opinion"):
        return second_opinion_output(True).model_dump_json()
    if text.startswith("INPUT KIND: rescue"):
        return rescue_output().model_dump_json()
    return diagnose_output().model_dump_json()


@pytest.fixture
async def wired(
    db: Database, manual_clock: ManualClock, fake_services: FakeWorld, ledger: Ledger
) -> tuple[Rig, WireLog]:
    client, log = wire_client(reply)
    gateway = Gateway(client, ledger, manual_clock)
    rig = await Rig(db, manual_clock, fake_services, FakeClaudeClient(), gateway).start()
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


def check(name: str, request_index: int, log: WireLog) -> dict[str, Any]:
    request = log.requests[request_index]
    body = request.json()
    actual = {"path": request.path, "betas": list(request.betas), "body": masked(body)}
    text = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    path = SNAPSHOTS / f"wire_{name}.json"
    if os.environ.get("UPDATE_AI_SNAPSHOTS"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert path.exists(), f"no snapshot for {name}: run with UPDATE_AI_SNAPSHOTS=1"
    assert text == path.read_text(encoding="utf-8")
    return body


async def test_diagnose_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    photos = (await rig.photo(plant, (10, 90, 30)), await rig.photo(plant, (60, 20, 80)))
    await rig.services.notes.add(rig.admin, plant, "moved it last week", source="card")
    result = await rig.intelligence.diagnose(
        DiagnosisRequest(
            plant_id=plant,
            attachment_ids=photos,
            symptoms=(SymptomKind.yellowing,),
            note="lower leaves are yellow",
        ),
        HELPER,
    )
    assert isinstance(result, DiagnosisResult)
    body = check("diagnose", 0, log)
    assert ROUTES[Route.diagnose].cache_policy is CachePolicy.system_5m
    assert count_markers(body) == 1 and body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["system"][0]  # block A carries none: one breakpoint
    assert body["model"] == "claude-sonnet-5-5" and body["thinking"] == {"type": "adaptive"}
    for forbidden in ("temperature", "top_p", "tools", "tool_choice"):
        assert forbidden not in body
    sent = [b for b in body["messages"][0]["content"] if b["type"] == "image"]
    stored = [await rig.services.photos.stored(a, PhotoSize.px2576) for a in photos]
    assert [base64.b64decode(b["source"]["data"]) for b in sent] == [s.data for s in stored]
    assert body["messages"][1]["role"] == "system"


async def test_rescue_plan_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    await rig.photo(plant, (10, 90, 30))
    await rig.photo(plant, (60, 20, 80))
    result = await rig.intelligence.rescue_plan(plant, ProtocolId(1), ADMIN)
    assert isinstance(result, RescuePlanResult)
    body = check("rescue_plan", 0, log)
    assert ROUTES[Route.rescue_plan].cache_policy is CachePolicy.none
    assert count_markers(body) == 0 and "cache_control" not in body
    assert body["model"] == "claude-opus-5-5" and body["stream"] is True
    assert [m["role"] for m in body["messages"]] == ["user", "system"]


async def test_second_opinion_wire_snapshot(wired: tuple[Rig, WireLog]) -> None:
    rig, log = wired
    plant = await rig.plant("Fern", species_key="ficus lyrata")
    await rig.services.notes.add(rig.admin, plant, "still drooping", source="card")
    result = await rig.intelligence.second_opinion(
        plant, SecondOpinionReason.stalled_recovery, ADMIN
    )
    assert isinstance(result, SecondOpinionResult)
    body = check("second_opinion", 0, log)
    assert count_markers(body) == 0 and body["model"] == "claude-opus-5-5"
    assert not any(b["type"] == "image" for b in body["messages"][0]["content"])


@pytest.mark.parametrize(
    "wire", [diagnose_schema.wire, rescue_schema.wire_rescue, rescue_schema.wire_opinion]
)
def test_the_real_schemas_carry_no_limits(wire: Any) -> None:
    schema, digest = wire()
    check_schema(schema)  # raises on a length, size or range limit
    assert len(digest) == 64
    blob = json.dumps(schema)
    for word in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "pattern"):
        assert word not in blob


def test_the_two_rescue_inputs_have_two_schemas_and_one_prompt() -> None:
    assert rescue_schema.wire_rescue()[1] != rescue_schema.wire_opinion()[1]
    assert ROUTES[Route.rescue_plan].model == "claude-opus-5-5"
    assert ROUTES[Route.diagnose].model == "claude-sonnet-5-5"
