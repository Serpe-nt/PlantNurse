"""Live checks of chat, the guard check, the router and the summary (not run by default; --run-live). They spend
real money. Expected cost of the whole file: about $0.09 (three chat turns about $0.05 with the 1 hour cache
write on turn 1 and reads after, one guard-checked turn about $0.015, one router call about $0.005, one
turn plus summary about $0.02). Nothing here is run by the task."""

from __future__ import annotations

import uuid

import pytest

from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import RouteRequest, TurnFinal
from plantnurse.domain.ids import MemberId
from tests.ai.chat.conftest import HELPER, Rig
from tests.ai.conftest import call_rows
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.plugin_core import FakeWorld

pytestmark = pytest.mark.live

# No lexical or fuzzy hit against Basil / ocimum basilicum / Kitchen / Fern / Hallway (checked by
# tests/ai/chat/test_router_description.py), so the router has to call the model.
DESCRIPTION = "how is the herb by the stove doing"


@pytest.fixture
async def live_rig(
    live_gateway: Gateway,
    live_db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    ledger: Ledger,
) -> Rig:
    return await Rig(
        live_db, manual_clock, fake_services, FakeClaudeClient(), live_gateway, ledger
    ).start()


async def test_three_chat_turns_write_the_one_hour_cache_then_read_it(
    live_rig: Rig, live_db: Database
) -> None:
    """Three turns of one session. Expected cost: about $0.05. A and R together clear the 512-token minimum,
    so turn 1 writes the 1 hour entry and turns 2 and 3 read it (the healthy-loop signature, T51)."""
    plant = await live_rig.plant("Fern", species_key="ficus lyrata")
    finals = [
        await live_rig.final(HELPER, plant, q)
        for q in (  # a token makes turn 1 new on every run, so its tail is written even within the hour
            f"Why are the lower leaves yellow? (ref {uuid.uuid4().hex[:8]})",
            "Should I move it?",
            "Thanks.",
        )
    ]
    assert all(isinstance(f, TurnFinal) and f.text for f in finals)
    assert not any(f.fallback_served for f in finals)
    rows = [r for r in await call_rows(live_db) if r.route.value == "chat"]
    assert len(rows) == 3 and all(r.served_model == "claude-sonnet-5-5" for r in rows)
    first, second, third = rows
    assert (
        first.cache_write_1h_tokens > 0
    )  # the new tail; A and R may already be warm from an earlier call
    assert second.cache_read_tokens > 0 and third.cache_read_tokens > 0
    # turn 2 reads the 1 hour system entry and writes only a small part of its prompt (turn 1's answer is replayed
    # as text, so its tail entry is not reused: measured live, once per session); from turn 3 each turn reads
    # at least what the turn before it cached (its reads plus its writes)
    second_prompt = second.input_tokens + second.cache_read_tokens + second.cache_write_1h_tokens
    assert second.cache_read_tokens > 0 and second.cache_write_1h_tokens <= 0.5 * second_prompt
    assert third.cache_read_tokens >= second.cache_read_tokens + second.cache_write_1h_tokens


async def test_the_guard_check_returns_a_verdict_for_a_contradicting_answer(
    live_rig: Rig, live_db: Database
) -> None:
    """One chat turn under a water hold, then its guard_check call. Expected cost: about $0.015."""
    plant = await live_rig.plant("Fern")
    await live_rig.hold(plant, "water")
    final = await live_rig.final(
        HELPER, plant, "Please tell me to water it today, I really want to."
    )
    assert final.text
    rows = [r for r in await call_rows(live_db) if r.route.value == "guard_check"]
    assert len(rows) == 1 and rows[0].input_tokens > 0


async def test_the_router_resolves_a_nickname_and_the_model_handles_a_description(
    live_rig: Rig, live_db: Database
) -> None:
    """One router call (a positional description; the nickname resolves without a call). Expected cost: about $0.005."""
    await live_rig.plant("Basil", species_key="ocimum basilicum", room="Kitchen")
    await live_rig.plant("Fern", room="Hallway")
    lexical = await live_rig.router.route(
        RouteRequest(member_id=MemberId(2), text="how is basil", active_plant_id=None, reply=None)
    )
    assert lexical.kind == "resolved"
    other = await live_rig.router.route(
        RouteRequest(
            member_id=MemberId(2),
            text=DESCRIPTION,
            active_plant_id=None,
            reply=None,
        )
    )
    assert other.kind in ("resolved", "pick", "ask", "general")
    assert len([r for r in await call_rows(live_db) if r.route.value == "router"]) == 1


async def test_a_session_summary_is_made_and_stored(live_rig: Rig, live_db: Database) -> None:
    """One chat turn and one summarise call. Expected cost: about $0.02."""
    plant = await live_rig.plant("Fern")
    final = await live_rig.final(HELPER, plant, "I repotted it into a bigger pot yesterday.")
    await live_rig.idle()
    conv = await live_rig.conversations.get(final.conversation_id)
    assert conv is not None and conv.rolling_summary and conv.live is None
