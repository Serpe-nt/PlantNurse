"""Live checks of the decision advisor, photo comparison and the weekly review in Batch mode (not run by default;
--run-live). They spend real money. Expected cost of the whole file: about $0.10 (the decision about $0.01, the
comparison with two 1568 px images about $0.03, the batch review about $0.02 at the Batch discount, plus the
poll). Nothing here is run by the task."""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from plantnurse.ai.gateway import Gateway
from plantnurse.ai.review import BATCH_KEY
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.ai import AdvisorFailure, DecisionProposal
from plantnurse.domain.enums import ComparisonOutcome, ViewType
from plantnurse.state import StateHandle
from tests.ai.conftest import call_rows
from tests.ai.decisions.conftest import Rig
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.plugin_core import FakeWorld

pytestmark = pytest.mark.live


@pytest.fixture
async def live_rig(
    live_gateway: Gateway,
    live_db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    state: StateHandle,
) -> Rig:
    return await Rig(
        live_db, manual_clock, fake_services, FakeClaudeClient(), live_gateway, state
    ).start()


async def test_one_decision_parses_into_a_proposal_inside_the_clamps(
    live_rig: Rig, live_db: Database
) -> None:
    """One daily_decision call for a stressed plant. Expected cost: about $0.01."""
    plant = await live_rig.plant("Fern", species_key="ficus lyrata")
    result = await live_rig.advisor.advise(await live_rig.evaluation_state(plant))
    assert isinstance(result, DecisionProposal | AdvisorFailure)
    rows = [r for r in await call_rows(live_db) if r.route.value == "daily_decision"]
    assert len(rows) == 1 and rows[0].served_model and rows[0].input_tokens > 0
    if isinstance(result, DecisionProposal):
        assert 0 <= result.due_in_days <= 30 and 1 <= result.review_in_days <= 14
        assert 0.0 <= result.confidence <= 1.0 and len(result.reason) <= 140


async def test_one_photo_comparison_answers_in_the_typed_set_and_repeats_from_the_cache(
    live_rig: Rig, live_db: Database
) -> None:
    """One photo_compare call with two flat-colour images (the answer is probably inconclusive). Expected cost: about $0.03."""
    plant = await live_rig.plant("Fern")
    earlier = await live_rig.photo(plant, ViewType.whole_plant, (20, 120, 40))
    live_rig.clock.advance(timedelta(days=7))
    later = await live_rig.photo(plant, ViewType.whole_plant, (30, 110, 50))
    first = await live_rig.comparer.compare(plant, later, earlier)
    assert first.outcome in ComparisonOutcome
    again = await live_rig.comparer.compare(plant, later, earlier)
    if first.inconclusive_reason not in ("refused", "truncated", "invalid_output", "unavailable"):
        assert again.from_cache is True
    rows = [r for r in await call_rows(live_db) if r.route.value == "photo_compare"]
    assert rows and rows[0].requested_model == "claude-sonnet-5-5"


async def test_a_weekly_review_in_batch_mode_is_created_and_collected(
    live_rig: Rig, live_db: Database
) -> None:
    """One stressed plant reviewed through the Message Batches API: create, poll until it ends (at most 30 minutes
    of polling here; real batches may take up to 24 hours, in which case the test stops and leaves the batch open),
    read by custom_id. Expected cost: about $0.02 (the Batch price is half)."""
    plant = await live_rig.plant("Fern", species_key="ficus lyrata")
    reviewer = live_rig.reviewer_in("batch")
    await reviewer.run(live_rig.clock.now())
    assert await reviewer._load() is not None
    for _ in range(60):
        await reviewer.collect(live_rig.clock.now())
        if await reviewer._load() is None:
            break
        await asyncio.sleep(30)
    else:
        pytest.skip(f"the batch ({BATCH_KEY}) had not ended after 30 minutes")
    rows = [r for r in await call_rows(live_db) if r.route.value == "weekly_review"]
    assert rows and any(r.is_batch for r in rows) and plant
