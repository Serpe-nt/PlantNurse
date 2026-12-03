"""The T36 wiring module: what register(container) provides, the two jobs and the purge subscriber."""

from __future__ import annotations

from datetime import time

import pytest

from plantnurse.ai.compare import PhotoComparer
from plantnurse.ai.decision import SqlDecisionAdvisor
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.ai.wiring.decisions import batch_canceller
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Interval, Weekly
from plantnurse.domain.ai import DecisionAdvisor, PhotoComparison
from plantnurse.domain.errors import AIUnavailable
from tests.fakes.claude_client import FakeClaudeClient


async def test_register_provides_the_advisor_and_the_comparison_and_adds_the_jobs(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    container = app.container
    try:
        assert isinstance(container.get(DecisionAdvisor), SqlDecisionAdvisor)
        assert isinstance(container.get(PhotoComparison), PhotoComparer)
        assert isinstance(container.get(WeeklyReviewer), WeeklyReviewer)
        weekly = container.jobs.get("ai.weekly_review")
        assert weekly.schedule == Weekly(weekday=1, at=time(5, 0)) and weekly.after == ()
        assert container.jobs.get("ai.weekly_review_collect").schedule == Interval(600)
        assert "ai.review_purge_plant" in container.events.subscribers()
    finally:
        await container.db.close()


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


async def test_a_batch_is_cancelled_through_the_client() -> None:
    client = _Client()
    await batch_canceller(client)("msgbatch_1")
    assert client.batches.cancelled == ["msgbatch_1"]


@pytest.mark.parametrize(
    "error", [ValueError("secret detail"), RuntimeError("boom"), OSError("closed")]
)
async def test_any_other_exception_is_unavailable_and_only_its_type_is_logged(
    error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("WARNING"), pytest.raises(AIUnavailable):
        await batch_canceller(_Client(error))("msgbatch_1")
    (record,) = [r for r in caplog.records if r.getMessage() == "batch cancel failed"]
    assert record.__dict__["error_type"] == type(error).__name__
    assert str(error) not in caplog.text


async def test_a_missing_client_cannot_cancel_a_batch() -> None:
    with pytest.raises(AIUnavailable):
        await batch_canceller(None)("msgbatch_1")
