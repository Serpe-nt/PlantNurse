"""QA A1: the weekly review labels intake and approximate care (bug 1) and repairs a stored review whose
record failed (bug 2); a batch read twice writes one ledger row per item (bug 5)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from plantnurse.ai.gateway import BatchItem, Gateway
from plantnurse.db.models.ai import AiCallRow, AnalysisRow
from plantnurse.domain.enums import CareKind, LastWateringBand, Route
from plantnurse.domain.errors import AIUnavailable
from plantnurse.domain.services import CareInput, WeeklyReview
from tests.ai import stubs
from tests.ai.conftest import call_rows
from tests.ai.decisions.conftest import Rig, review_output
from tests.ai.decisions.test_review import digest, reviews
from tests.fakes import claude_client as cc
from tests.fakes.claude_client import FakeClaudeClient, _Batches, ok


async def test_the_review_flags_intake_and_approximate_care(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    care = rig.services.care
    await care.log_intake_watering(rig.admin, plant, LastWateringBand.few_days)
    await care.log_care(rig.admin, plant, CareInput(kind=CareKind.feed, approximate=True))
    await care.log_care(rig.admin, plant, CareInput(kind=CareKind.water, amount_ml=200))
    rig.fake.script("weekly_review", ok(review_output()))
    await rig.reviewer.run(rig.clock.now())
    text = rig.fake.requests[-1].body["messages"][0]["content"][-1]["text"]
    lines = text.split("Care:\n", 1)[1].split("\nOpen symptoms:", 1)[0].splitlines()
    assert any(x.endswith(" water (reported at intake, approximate)") for x in lines), lines
    assert any(x.endswith(" feed (approximate)") for x in lines), lines
    assert any(x.endswith(" water, 200 ml") for x in lines), lines


# -- bug 2 ---------------------------------------------------------------------------------------
def fail_once(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    health = rig.services.health
    real = health.record_review
    attempts: list[int] = []

    async def flaky(actor: Any, plant_id: Any, review: WeeklyReview) -> Any:
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("the health store is down")
        return await real(actor, plant_id, review)

    monkeypatch.setattr(health, "record_review", flaky)
    return attempts


async def test_a_failed_record_is_repaired_by_the_next_run_with_no_second_call(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant("Fern")
    attempts = fail_once(rig, monkeypatch)
    rig.fake.script("weekly_review", ok(review_output(digest="Fern digest.")), repeat=True)
    await rig.reviewer.run(rig.clock.now())  # stored, then the record fails
    assert await reviews(rig, plant) == [] and rig.calls("weekly_review") == 1
    await rig.reviewer.run(rig.clock.now())  # recorded from the stored result
    assert len(await reviews(rig, plant)) == 1 and rig.calls("weekly_review") == 1
    assert await digest(rig, plant) == "Fern digest." and len(attempts) == 2
    await rig.reviewer.run(rig.clock.now())  # and exactly once
    assert len(await reviews(rig, plant)) == 1 and len(attempts) == 2
    assert rig.calls("weekly_review") == 1


async def test_a_second_weeks_identical_review_is_repaired_when_its_apply_failed_once(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("weekly_review", ok(review_output(digest="Same digest.")), repeat=True)
    await rig.reviewer.run(rig.clock.now())
    assert len(await reviews(rig, plant)) == 1
    rig.clock.advance(timedelta(days=7))  # a new ISO week, the same review content
    attempts = fail_once(rig, monkeypatch)
    await rig.reviewer.run(rig.clock.now())
    assert len(await reviews(rig, plant)) == 1 and rig.calls("weekly_review") == 2
    # the stored result is applied, though it equals last week's
    await rig.reviewer.run(rig.clock.now())
    assert len(await reviews(rig, plant)) == 2 and rig.calls("weekly_review") == 2
    await rig.reviewer.run(rig.clock.now())  # and once
    assert len(await reviews(rig, plant)) == 2 and len(attempts) == 2
    async with rig.db.session() as session:
        flags = (await session.execute(select(AnalysisRow.applied))).scalars().all()
    assert all(flags)


# -- bug 5 ---------------------------------------------------------------------------------------
ROUTE = Route.weekly_review


async def test_a_batch_read_twice_after_a_failed_stream_has_one_row_per_item(
    gateway: Gateway, fake: FakeClaudeClient, db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ("wr-1-2026W49", "wr-2-2026W49", "wr-3-2026W49")
    items = {i: BatchItem(i, stubs.parts(ROUTE), stubs.binding(ROUTE)) for i in ids}
    batch_id = await gateway.submit_batch(ROUTE, list(items.values()))
    usage = cc.Usage(input_tokens=1000, output_tokens=500)
    fake.script_batch(ids[0], cc.ok(stubs.stub_out(answer="one"), usage))
    fake.script_batch(ids[1], cc.server_error(500))
    fake.script_batch(ids[2], cc.ok(stubs.stub_out(answer="three"), usage))
    fake.finish_batch(batch_id)
    real = _Batches.results
    broken = {"on": True}

    async def results(self: _Batches, bid: str) -> AsyncIterator[Any]:
        stream = await real(self, bid)

        async def cut() -> AsyncIterator[Any]:
            sent = 0
            async for entry in stream:
                if broken["on"] and sent == 1:
                    raise ConnectionError("the results stream dropped")
                sent += 1
                yield entry

        return cut()

    monkeypatch.setattr(_Batches, "results", results)
    with pytest.raises(AIUnavailable):
        await gateway.read_batch(ROUTE, batch_id, items)
    broken["on"] = False
    for _ in range(2):  # the collect job reads again, and once more after a crash before it cleared
        out = await gateway.read_batch(ROUTE, batch_id, items)
        assert set(out) == set(ids)
    rows = await call_rows(db)
    assert sorted(r.batch_custom_id or "" for r in rows) == list(ids)
    async with db.session() as session:
        total = (await session.execute(select(func.count()).select_from(AiCallRow))).scalar_one()
    assert total == 3


async def test_the_same_plant_errored_in_two_batches_of_one_week_has_two_rows(
    gateway: Gateway, fake: FakeClaudeClient, db: Any
) -> None:
    cid = "wr-1-2026W49"
    items = {cid: BatchItem(cid, stubs.parts(ROUTE), stubs.binding(ROUTE))}
    fake.script_batch(cid, cc.server_error(500))
    batches = []
    for _ in range(2):  # the second is the next run's batch after the first failed for the plant
        batch_id = await gateway.submit_batch(ROUTE, list(items.values()))
        fake.finish_batch(batch_id)
        batches.append(batch_id)
    for batch_id in (*batches, batches[0]):  # and the first is read once more
        out = await gateway.read_batch(ROUTE, batch_id, items)
        assert isinstance(out[cid], AIUnavailable)
    rows = await call_rows(db)
    assert [r.batch_custom_id for r in rows] == [cid, cid]
    assert {(r.diagnostics or {}).get("batch_id") for r in rows} == set(batches)
