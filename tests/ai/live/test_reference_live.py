"""Live reference-set run and live pack (not run by default; --run-live). They spend real money and the Chief
runs them only with the owner's approval, through the scripts. Expected cost: the reference set about $4 to $6, the
pack about $2 to $3. Nothing here is run by the task."""

from __future__ import annotations

import pytest
from anthropic import AsyncAnthropic

from plantnurse.ai.reference import DEFAULT_SET_DIR, replay_reference_set

pytestmark = pytest.mark.live


async def test_the_decision_cases_against_the_real_model(live_client: AsyncAnthropic) -> None:
    """The 24 decision cases only (about $0.30): after the guards no answer contradicts the evidence."""
    report = await replay_reference_set(
        DEFAULT_SET_DIR, mode="live", client=live_client, only_kinds=frozenset({"decision"})
    )
    after = {c.check: c for c in report.after_guards}
    contradictions = after["decision_no_contradiction"]
    assert contradictions.passed == contradictions.total
    assert report.cost_micros > 0
