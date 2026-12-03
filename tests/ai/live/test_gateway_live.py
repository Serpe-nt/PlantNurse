"""Live checks of the gateway (not run by default; --run-live). Expected cost in each docstring."""

from __future__ import annotations

import pytest

from plantnurse.ai.gateway import Gateway, RouteResult
from plantnurse.ai.layout import Parts, Turn
from plantnurse.container import Database
from plantnurse.domain.enums import Route
from tests.ai import stubs
from tests.ai.conftest import call_rows

pytestmark = pytest.mark.live
SONNET = "claude-sonnet-5-5"


async def structured(gateway: Gateway, topic: str) -> RouteResult:
    route = Route.photo_compare
    parts = Parts(
        dossier="Dossier stub: a fern in a bright room.",
        input_text=f"Reply with answer, score and tags. Topic: {topic}",
    )
    return await gateway.run(route, parts, binding=stubs.binding(route))


async def test_one_shot_system_block_is_read_from_the_cache_on_the_second_call(
    live_gateway: Gateway, live_db: Database
) -> None:
    """Two sequential one-shot calls, system-only 5 minute policy: the second reads the system cache.
    Expected cost: about $0.02."""
    first = await structured(live_gateway, "watering")
    second = await structured(live_gateway, "light")
    assert first.ok and second.ok
    rows = await call_rows(live_db)
    assert rows[0].cache_write_5m_tokens > 0 or rows[0].cache_read_tokens > 0
    assert rows[1].cache_read_tokens > 0


async def test_chat_reads_the_cache_on_turn_two_and_wrote_one_hour_on_turn_one(
    live_gateway: Gateway, live_db: Database
) -> None:
    """Two turns of one stub chat session: turn 1 shows a 1-hour write, turn 2 reads the cache.
    Expected cost: about $0.02."""
    route = Route.chat
    opening = stubs.parts(
        route, images=(), guard="Today: stub facts. Guarded advice: check the soil first."
    )
    first = await live_gateway.run(route, opening, binding=stubs.binding(route))
    assert first.ok and isinstance(first.output, str)
    later = (Turn("assistant", first.output), Turn("user", "And how much light does it want?"))
    second = await live_gateway.run(
        route, Parts(**{**opening.__dict__, "later": later}), binding=stubs.binding(route)
    )
    assert second.ok
    rows = await call_rows(live_db)
    assert rows[0].cache_write_1h_tokens > 0
    assert rows[1].cache_read_tokens > 0


async def test_block_a_alone_clears_the_cache_minimum(live_gateway: Gateway) -> None:
    """Count tokens of block A alone: at least 512. Expected cost: free."""
    assert await live_gateway.count_shared_prompt_tokens(SONNET) >= 512
    assert await live_gateway.count_shared_prompt_tokens("claude-opus-5-5") >= 512


async def test_a_mid_conversation_system_message_with_fallbacks_is_accepted(
    live_gateway: Gateway, live_db: Database
) -> None:
    """A request with a system message after the user message and fallbacks on is accepted and the
    served model is recorded. Expected cost: about $0.01."""
    route = Route.diagnose
    parts = stubs.parts(route, images=())
    result = await live_gateway.run(route, parts, binding=stubs.binding(route))
    assert result.served_model is not None and result.stop_reason is not None
    (row,) = await call_rows(live_db)
    assert row.served_model == result.served_model
