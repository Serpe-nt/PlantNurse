"""QA7 weekly_review_state-1: a batch whose retrieve keeps failing is cancelled after 24 h (ai-routes.md 11.4)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from plantnurse.domain.errors import AIUnavailable
from tests.ai.decisions.conftest import Rig, review_output
from tests.ai.decisions.test_review import start_batch
from tests.fakes.claude_client import ok


@pytest.mark.parametrize("cancel_fails", [False, True])
async def test_an_unreadable_batch_is_cancelled_after_24_hours_and_cleared(
    rig: Rig, monkeypatch: pytest.MonkeyPatch, cancel_fails: bool
) -> None:
    await rig.plant("Fern")
    reviewer, batch_id = await start_batch(rig)

    async def broken(_: str) -> bool:
        raise AIUnavailable("retrieve failed")

    monkeypatch.setattr(rig.gateway, "batch_ended", broken)
    if cancel_fails:

        async def cancel_broken(_: str) -> None:
            raise AIUnavailable("cancel failed")

        monkeypatch.setattr(reviewer, "_cancel", cancel_broken)
    rig.clock.advance(timedelta(hours=23))
    await reviewer.collect(rig.clock.now())
    assert rig.cancelled == [] and await reviewer._load() is not None  # young: the next tick tries
    rig.clock.advance(timedelta(hours=2))
    rig.fake.script("weekly_review", ok(review_output()))
    await reviewer.collect(rig.clock.now())
    assert await reviewer._load() is None  # given up: a later weekly batch is no longer blocked
    if not cancel_fails:
        assert rig.cancelled == [batch_id]
    assert rig.calls("weekly_review") == 1  # its item is retried directly
