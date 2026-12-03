"""The recording side of the ledger: rows, sums, costs, stage counters (acceptance 8 and 12)."""

from __future__ import annotations

from datetime import UTC, datetime

from plantnurse.ai.ledger import Ledger
from plantnurse.container import Database
from plantnurse.domain.ai import AiCallRecord, AttemptUsage
from plantnurse.domain.enums import Effort, Route, RouterStage
from plantnurse.state import StateHandle
from tests.ai.conftest import call_rows, seed_plants

S, OP = "claude-sonnet-5-5", "claude-opus-5-5"
AT = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


def attempt(model: str = S) -> AttemptUsage:
    return AttemptUsage(
        model=model,
        input_tokens=1000,
        cache_write_5m_tokens=2000,
        cache_write_1h_tokens=3000,
        cache_read_tokens=4000,
        output_tokens=500,
    )


def record(**changes: object) -> AiCallRecord:
    base: dict[str, object] = {
        "route": Route.diagnose,
        "requested_model": S,
        "served_model": S,
        "effort": Effort.high,
        "prompt_version_shared": "shared_v1",
        "prompt_version_route": "diagnose_v1",
        "attempts": (attempt(),),
        "started_at": AT,
    }
    return AiCallRecord(**{**base, **changes})


async def test_every_field_is_stored(ledger: Ledger, db: Database) -> None:
    (plant,) = await seed_plants(db, ["Fern"])
    call_id = await ledger.record_call(
        record(
            schema_hash="abc",
            latency_ms=1200,
            ttft_ms=300,
            stop_reason="refusal",
            refusal_category="bio",
            error_kind="refused",
            response_id="msg_1",
            clamped_fields=("score", "score"),
            diagnostics={"cache_miss_reason": None},
            plant_id=plant,
            session_id="s",
            batch_custom_id="wr-1",
            is_batch=True,
            fallback_served=True,
        )
    )
    (row,) = await call_rows(db)
    assert row.id == call_id
    assert (row.schema_hash, row.latency_ms, row.ttft_ms, row.response_id) == (
        "abc",
        1200,
        300,
        "msg_1",
    )
    assert (row.stop_reason, row.refusal_category, row.error_kind) == ("refusal", "bio", "refused")
    assert row.clamped_fields == ["score", "score"] and row.diagnostics == {
        "cache_miss_reason": None
    }
    assert (row.plant_id, row.session_id, row.batch_custom_id) == (plant, "s", "wr-1")
    assert row.is_batch and row.fallback_served and row.started_at == AT


async def test_cost_examples_are_stored(ledger: Ledger, db: Database) -> None:
    await ledger.record_call(record())
    await ledger.record_call(
        record(
            route=Route.rescue_plan, requested_model=OP, served_model=OP, attempts=(attempt(OP),)
        )
    )
    await ledger.record_call(record(is_batch=True))
    await ledger.record_call(record(attempts=(attempt(S), attempt(OP)), fallback_served=True))
    rows = await call_rows(db)
    assert [r.cost_micros for r in rows] == [24_400, 48_800, 12_200, 73_200]
    assert rows[3].input_tokens == 2000 and rows[3].output_tokens == 1000  # sums over the attempts


async def test_an_unknown_model_is_written_and_flagged(ledger: Ledger, db: Database) -> None:
    await ledger.record_call(
        record(served_model="claude-unknown-9", attempts=(attempt("claude-unknown-9"),))
    )
    (row,) = await call_rows(db)
    assert row.cost_unknown and row.cost_micros == 0 and row.input_tokens == 1000


async def test_a_call_with_no_attempts_is_still_a_row(ledger: Ledger, db: Database) -> None:
    await ledger.record_call(record(attempts=(), served_model=None, error_kind="unavailable"))
    (row,) = await call_rows(db)
    assert (row.input_tokens, row.cost_micros, row.error_kind) == (0, 0, "unavailable")


async def test_router_stages_count_in_the_household_month(
    ledger: Ledger, db: Database, state: StateHandle
) -> None:
    late_march = datetime(2026, 3, 31, 23, 30, tzinfo=UTC)  # April in Berlin
    await ledger.record_router_stage(RouterStage.reply_mapped, late_march)
    await ledger.record_router_stage(RouterStage.reply_mapped, late_march)
    await ledger.record_router_stage(RouterStage.model, AT)
    async with db.session() as session:
        assert await state.get(session, "router_stages:2026-04") == {"1": 2}
        assert await state.get(session, "router_stages:2026-12") == {"5": 1}


async def test_fence_truncations_merge_into_the_current_month(
    ledger: Ledger, db: Database, state: StateHandle
) -> None:
    await ledger.add_fence_truncations({})
    await ledger.add_fence_truncations({"note": 2})
    await ledger.add_fence_truncations({"note": 1, "caption": 4})
    async with db.session() as session:
        assert await state.get(session, "fence_truncations:2026-12") == {"note": 3, "caption": 4}
