"""The T36 wiring module: what register(container) provides, the two jobs and the purge subscriber."""

from __future__ import annotations

from datetime import time

from plantnurse.ai.compare import PhotoComparer
from plantnurse.ai.decision import SqlDecisionAdvisor
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Interval, Weekly
from plantnurse.domain.ai import DecisionAdvisor, PhotoComparison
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
