"""Batch items: matched by custom_id, one ledger row each, no fallbacks (shared fake client)."""

from __future__ import annotations

import pytest

from plantnurse.ai.errors import LayoutError
from plantnurse.ai.gateway import BatchItem, Gateway, RouteResult
from plantnurse.container import Database
from plantnurse.domain.enums import Route
from plantnurse.domain.errors import AIUnavailable
from tests.ai import stubs
from tests.ai.conftest import call_rows
from tests.fakes import claude_client as cc
from tests.fakes.claude_client import FakeClaudeClient, Usage

ROUTE = Route.weekly_review
USAGE = Usage(
    input_tokens=1000,
    cache_write_5m_tokens=2000,
    cache_write_1h_tokens=3000,
    cache_read_tokens=4000,
    output_tokens=500,
)


def item(custom_id: str, **parts: str) -> BatchItem:
    return BatchItem(custom_id, stubs.parts(ROUTE, **parts), stubs.binding(ROUTE))


async def test_results_are_matched_by_custom_id_not_position(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    items = {
        i.custom_id: i for i in (item("wr-1-2026W49"), item("wr-2-2026W49"), item("wr-3-2026W49"))
    }
    batch_id = await gateway.submit_batch(ROUTE, list(items.values()))
    (created,) = (r for r in fake.requests if r.surface == "messages.batches.create")
    assert [r["custom_id"] for r in created.body["requests"]] == list(items)
    assert not {"fallbacks", "stream"} & set(created.body["requests"][0]["params"])
    assert not await gateway.batch_ended(batch_id)

    fake.script_batch("wr-1-2026W49", cc.ok(stubs.stub_out(answer="one"), USAGE))
    fake.script_batch("wr-2-2026W49", cc.refusal("general_harms"))
    fake.script_batch("wr-3-2026W49", cc.ok(stubs.stub_out(answer="three"), USAGE))
    fake.finish_batch(batch_id)
    fake._batches[batch_id]["results"].reverse()  # results arrive in any order
    assert await gateway.batch_ended(batch_id)

    results = await gateway.read_batch(ROUTE, batch_id, items)
    assert set(results) == set(items)
    one, two, three = (results[k] for k in items)
    assert isinstance(one, RouteResult) and one.output == stubs.stub_out(answer="one")
    assert isinstance(two, RouteResult) and two.outcome == "refused"
    assert isinstance(three, RouteResult) and three.output == stubs.stub_out(answer="three")

    rows = await call_rows(db)
    assert sorted(r.batch_custom_id or "" for r in rows) == list(items)
    assert all(r.is_batch for r in rows)
    ok_rows = [r for r in rows if r.error_kind is None]
    assert [r.cost_micros for r in ok_rows] == [12_200, 12_200]  # half price


async def test_an_errored_item_comes_back_as_an_error_value(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    items = {"wr-9-2026W49": item("wr-9-2026W49")}
    batch_id = await gateway.submit_batch(ROUTE, list(items.values()))
    fake.script_batch("wr-9-2026W49", cc.server_error(500))
    fake.finish_batch(batch_id)
    results = await gateway.read_batch(ROUTE, batch_id, items)
    assert isinstance(results["wr-9-2026W49"], AIUnavailable)
    (row,) = await call_rows(db)
    assert (row.error_kind, row.is_batch) == ("unavailable", True)


@pytest.mark.parametrize("bad", ["", "a b", "x" * 65, "wr/1"])
async def test_a_bad_custom_id_is_refused(gateway: Gateway, bad: str) -> None:
    with pytest.raises(LayoutError):
        await gateway.submit_batch(ROUTE, [item(bad)])
