"""Acceptance 13: wire snapshots of the real identify and species_profile requests with canned inputs
(the real SDK over a mock transport), the schema-walk check on the real schemas and the cache markers.
To update on purpose: UPDATE_AI_SNAPSHOTS=1 pytest tests/ai/species/test_wire_species.py"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
from typing import Any

import pytest

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.fake_client import WireLog, wire_client
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.routes import ROUTES
from plantnurse.ai.schemas import identify as identify_schema
from plantnurse.ai.schemas import species as species_schema
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.ai.structured import check_schema
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.enums import CachePolicy, Route
from tests.ai.species.conftest import Album
from tests.fakes.factories_edges import identify_output, species_output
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
    if "Level:" in text:
        return species_output().model_dump_json()
    return identify_output(0.9, names=["Monstera deliciosa"]).model_dump_json()


@pytest.fixture
def wired(ledger: Ledger, manual_clock: ManualClock) -> tuple[Gateway, WireLog]:
    client, log = wire_client(reply)
    return Gateway(client, ledger, manual_clock), log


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


def check(name: str, log: WireLog) -> dict[str, Any]:
    (request,) = log.requests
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


def markers_match_the_route_table(body: dict[str, Any], route: Route) -> None:
    assert ROUTES[route].cache_policy is CachePolicy.system_5m  # one-shot routes (ai-routes.md 4)
    assert count_markers(body) == 1 and "cache_control" not in body
    assert body["system"][-1]["cache_control"] == {"type": "ephemeral"}
    assert "cache_control" not in body["system"][0]  # block A carries none: one breakpoint


async def test_identify_wire_snapshot(
    wired: tuple[Gateway, WireLog],
    db: Database,
    manual_clock: ManualClock,
    album: Album,
    fake_services: FakeWorld,
) -> None:
    gateway, log = wired
    species = SqlSpeciesKnowledge(db=db, gateway=gateway, clock=manual_clock)
    identifier = Identifier(
        gateway=gateway,
        analyses=Analyses(db, manual_clock),
        species=species,
        photos=lambda: album.photos,
    )
    ids = (await album.add((10, 90, 30)), await album.add((60, 20, 80)))
    result = await identifier.identify(ids, await fake_services.admin(), "bought last week")
    assert result.outcome == "identified"
    body = check("identify", log)
    markers_match_the_route_table(body, Route.identify)
    sent = [b for b in body["messages"][0]["content"] if b["type"] == "image"]
    assert [base64.b64decode(b["source"]["data"]) for b in sent] == [
        (await album.stored(i)).data for i in ids
    ]


async def test_species_profile_wire_snapshot(
    wired: tuple[Gateway, WireLog], db: Database, manual_clock: ManualClock
) -> None:
    gateway, log = wired
    species = SqlSpeciesKnowledge(db=db, gateway=gateway, clock=manual_clock)
    profile = await species.get_or_create("Monstera deliciosa")
    assert profile.version == 1
    body = check("species_profile", log)
    markers_match_the_route_table(body, Route.species_profile)
    assert not any(b["type"] == "image" for b in body["messages"][0]["content"])


@pytest.mark.parametrize("wire", [identify_schema.wire, species_schema.wire])
def test_the_real_schemas_carry_no_limits(wire: Any) -> None:
    schema, digest = wire()
    check_schema(schema)  # raises on a length, size or range limit
    assert len(digest) == 64
    blob = json.dumps(schema)
    for word in ("minLength", "maxLength", "minimum", "maximum", "minItems", "maxItems", "pattern"):
        assert word not in blob
