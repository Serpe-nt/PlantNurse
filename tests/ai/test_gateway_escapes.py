"""Round 1, item 4: nothing but AIError leaves `run` or `stream`.

A feature's postprocess is foreign code, a feature's output model can break the schema rules and a ledger
record can fail to validate; none of these may escape as a bare KeyError, SchemaError or ValidationError.
"""

from __future__ import annotations

from typing import Any, cast

import pytest
from pydantic import BaseModel, Field

from plantnurse.ai.gateway import NO_CONTEXT, Binding, CallContext, Gateway, RouteResult
from plantnurse.container import Database
from plantnurse.domain.enums import Route
from plantnurse.domain.errors import AIError
from tests.ai import stubs
from tests.ai.conftest import call_rows
from tests.fakes import claude_client as cc
from tests.fakes.claude_client import FakeClaudeClient


def explode(_: BaseModel) -> tuple[BaseModel, tuple[str, ...]]:
    raise KeyError("missing")


@pytest.mark.parametrize("route", [Route.diagnose, Route.rescue_plan])  # one-shot and streamed
async def test_a_raising_postprocess_is_invalid_output_with_a_row(
    gateway: Gateway, fake: FakeClaudeClient, db: Database, route: Route
) -> None:
    fake.script(route.value, cc.ok(stubs.stub_out()))
    items = [
        item
        async for item in gateway.stream(
            route, stubs.parts(route), binding=stubs.binding(route), postprocess=explode
        )
    ]
    final = items[-1]
    assert isinstance(final, RouteResult)
    assert (final.outcome, final.output) == ("invalid_output", None)
    assert final.ai_call_id is not None
    (row,) = await call_rows(db)
    assert (row.error_kind, row.stop_reason) == ("invalid_output", "end_turn")


async def test_a_postprocess_that_raises_through_run(
    gateway: Gateway, fake: FakeClaudeClient, db: Database
) -> None:
    fake.script("diagnose", cc.ok(stubs.stub_out()))
    result = await gateway.run(
        Route.diagnose,
        stubs.parts(Route.diagnose),
        binding=stubs.binding(Route.diagnose),
        postprocess=explode,
    )
    assert result.outcome == "invalid_output"
    assert len(await call_rows(db)) == 1


class Limited(BaseModel):
    answer: str = Field(max_length=5)  # a limit in a structured-output schema is a bug


async def test_a_schema_that_breaks_the_rules_is_an_ai_error_and_sends_nothing(
    gateway: Gateway, fake: FakeClaudeClient
) -> None:
    binding = Binding(stubs.binding(Route.diagnose).a, stubs.binding(Route.diagnose).r, Limited)
    with pytest.raises(AIError):
        await gateway.run(Route.diagnose, stubs.parts(Route.diagnose), binding=binding)
    assert not fake.requests


@pytest.mark.parametrize("fail", ["ok", "sdk_error"])
async def test_an_invalid_ledger_record_never_escapes(
    gateway: Gateway, fake: FakeClaudeClient, db: Database, fail: str
) -> None:
    ctx = CallContext(plant_id=cast(Any, "not-an-id"))  # AiCallRecord rejects it
    assert ctx != NO_CONTEXT
    if fail == "ok":
        fake.script("diagnose", cc.ok(stubs.stub_out()))
        result = await gateway.run(
            Route.diagnose,
            stubs.parts(Route.diagnose),
            binding=stubs.binding(Route.diagnose),
            ctx=ctx,
        )
        assert result.ok and result.ai_call_id is None  # the answer is kept, only the row is lost
    else:
        fake.script("diagnose", cc.rate_limit())
        with pytest.raises(AIError):
            await gateway.run(
                Route.diagnose,
                stubs.parts(Route.diagnose),
                binding=stubs.binding(Route.diagnose),
                ctx=ctx,
            )
    assert await call_rows(db) == []
