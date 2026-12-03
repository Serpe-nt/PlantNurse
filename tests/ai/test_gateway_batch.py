"""Batch items: matched by custom_id, one ledger row each, no fallbacks (shared fake client)."""

from __future__ import annotations

import anthropic
import httpx2
import pytest

from plantnurse.ai.errors import LayoutError
from plantnurse.ai.gateway import BatchItem, Gateway, RouteResult
from plantnurse.ai.layout import Parts
from plantnurse.ai.ledger import Ledger
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.enums import Route
from plantnurse.domain.errors import AIRequestRejected, AIUnavailable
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
    fake.finish_batch(batch_id, order=list(reversed(list(items))))  # results arrive in any order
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


async def test_a_rejected_batch_item_is_a_rejection_with_its_kind_on_the_row(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    items = {"wr-8-2026W49": item("wr-8-2026W49"), "wr-9-2026W49": item("wr-9-2026W49")}
    batch_id = await gateway.submit_batch(ROUTE, list(items.values()))
    fake.script_batch("wr-8-2026W49", cc.rejected(400))
    fake.script_batch("wr-9-2026W49", cc.invalid("not json", USAGE))
    fake.finish_batch(batch_id)
    results = await gateway.read_batch(ROUTE, batch_id, items)
    assert isinstance(results["wr-8-2026W49"], AIRequestRejected)
    invalid = results["wr-9-2026W49"]
    assert isinstance(invalid, RouteResult) and invalid.outcome == "invalid_output"
    rows = {r.batch_custom_id: r for r in await call_rows(db)}
    assert rows["wr-8-2026W49"].error_kind == "rejected"
    assert rows["wr-9-2026W49"].error_kind == "invalid_output"


def test_the_sdk_shaped_errored_result_is_read_from_the_inner_error() -> None:
    from types import SimpleNamespace as NS

    from plantnurse.ai.gateway import batch_item_rejected

    wire = NS(type="errored", error=NS(type="error", error=NS(type="invalid_request_error")))
    overloaded = NS(type="errored", error=NS(type="error", error=NS(type="overloaded_error")))
    assert batch_item_rejected(wire) and not batch_item_rejected(overloaded)
    assert not batch_item_rejected(NS(type="expired"))


async def test_a_caller_bug_in_count_tokens_or_submit_batch_is_a_layout_error(
    gateway: Gateway,
) -> None:
    with pytest.raises(LayoutError):
        await gateway.count_tokens("no_such_route", Parts(input_text="x"))  # type: ignore[arg-type]
    with pytest.raises(LayoutError):
        await gateway.count_tokens(ROUTE, None)  # type: ignore[arg-type]
    with pytest.raises(LayoutError):
        await gateway.submit_batch("no_such_route", [item("wr-1-2026W49")])  # type: ignore[arg-type]
    with pytest.raises(LayoutError):
        await gateway.submit_batch(ROUTE, [BatchItem("wr-1-2026W49", None)])  # type: ignore[arg-type]


class _Batches:
    def __init__(self, error: Exception | None) -> None:
        self.error = error
        self.cancelled: list[str] = []

    async def cancel(self, batch_id: str) -> None:
        if self.error is not None:
            raise self.error
        self.cancelled.append(batch_id)


class _Client:
    def __init__(self, error: Exception | None = None) -> None:
        self.batches = _Batches(error)
        self.messages = self

    def with_options(self, **options: object) -> _Client:
        return self


def cancelling(client: _Client | None, ledger: Ledger, clock: ManualClock) -> Gateway:
    return Gateway(client, ledger, clock)


async def test_cancel_batch_goes_through_the_client(
    ledger: Ledger, manual_clock: ManualClock
) -> None:
    client = _Client()
    await cancelling(client, ledger, manual_clock).cancel_batch("msgbatch_1")
    assert client.batches.cancelled == ["msgbatch_1"]


def _status_error(status: int) -> anthropic.APIStatusError:
    request = httpx2.Request("POST", "https://api.invalid/v1")
    return anthropic.APIStatusError(
        "x", response=httpx2.Response(status, request=request), body=None
    )


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (ValueError("secret detail"), AIUnavailable),
        (OSError("closed"), AIUnavailable),
        (_status_error(529), AIUnavailable),
        (_status_error(404), AIRequestRejected),
    ],
)
async def test_cancel_batch_errors_are_typed_and_log_the_type_only(
    error: Exception,
    kind: type[Exception],
    ledger: Ledger,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level("WARNING"), pytest.raises(kind):
        await cancelling(_Client(error), ledger, manual_clock).cancel_batch("msgbatch_1")
    assert "secret detail" not in caplog.text


async def test_cancel_batch_without_a_client_is_unavailable(
    ledger: Ledger, manual_clock: ManualClock
) -> None:
    with pytest.raises(AIUnavailable):
        await cancelling(None, ledger, manual_clock).cancel_batch("msgbatch_1")
