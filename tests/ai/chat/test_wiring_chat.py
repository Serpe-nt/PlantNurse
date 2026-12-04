"""The T31 wiring module: what register(container) provides, the idle job and the three subscribers."""

from __future__ import annotations

from plantnurse.ai.chat import SqlChat
from plantnurse.ai.router import SqlRouter
from plantnurse.ai.wiring.chat import IDLE_JOB_SECONDS
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Interval
from plantnurse.domain.ai import Chat, Router
from tests.fakes.claude_client import FakeClaudeClient


async def test_register_provides_chat_and_router_and_adds_the_job_and_subscribers(
    migrated_db: Settings, manual_clock: ManualClock
) -> None:
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    container = app.container
    try:
        assert isinstance(container.get(Chat), SqlChat)
        assert isinstance(container.get(Router), SqlRouter)
        job = container.jobs.get("ai.close_idle_sessions")
        assert job.schedule == Interval(IDLE_JOB_SECONDS) == Interval(600) and job.after == ()
        names = container.events.subscribers()
        for name in ("ai.member_removed", "ai.purge_conversations", "ai.chat_photo_deleted"):
            assert name in names
    finally:
        await container.db.close()
