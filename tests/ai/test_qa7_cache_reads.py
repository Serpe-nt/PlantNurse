"""QA7 lang_cost_state-2: calls that never reached the model are not cache calls (ai-routes.md 7 rule 3, 8 rule 1)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.domain.enums import Route
from tests.ai.test_ledger_queries import APRIL, rec, use


@pytest.mark.parametrize("kind", ["unavailable", "date_guard", "rejected"])
async def test_twenty_calls_that_never_reached_the_model_are_not_flagged(
    ledger: Ledger, queries: SqlLedgerQueries, kind: str
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    for _ in range(20):
        await ledger.record_call(
            rec(Route.daily_decision, at, use(), error_kind=kind, served_model=None)
        )
    assert await queries.cache_reads(APRIL) == ()
    warning = next(
        w for w in await queries.cache_warnings(APRIL) if w.route is Route.daily_decision
    )
    assert (warning.calls, warning.flagged) == (0, False)
    (spend,) = await queries.spend_by_route_model(APRIL)  # spend and call totals still count them
    assert spend.totals.calls == 20


async def test_a_refused_call_that_carried_tokens_still_counts(
    ledger: Ledger, queries: SqlLedgerQueries
) -> None:
    at = datetime(2026, 4, 10, 9, 0, tzinfo=UTC)
    for _ in range(20):
        await ledger.record_call(
            rec(
                Route.daily_decision, at, use(input_tokens=900, cache_read_tokens=100),
                error_kind="refused",
            )
        )  # fmt: skip
    warning = next(
        w for w in await queries.cache_warnings(APRIL) if w.route is Route.daily_decision
    )
    assert (warning.calls, warning.flagged) == (20, True)  # 0.1 < 0.3
