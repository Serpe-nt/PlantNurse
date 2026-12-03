"""Fixtures of the T51 hardening tests: records straight into the real ledger, and the app container with the
services and nudges fakes provided."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest

from plantnurse.ai.ledger import Ledger
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container
from plantnurse.domain.ai import AiCallRecord, AttemptUsage
from plantnurse.domain.enums import Effort, Route
from plantnurse.domain.nudges import AdminNotices
from plantnurse.domain.services import Household
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.plugin_core import FakeWorld

SONNET = "claude-sonnet-5-5"


def record(
    route: Route = Route.chat,
    *,
    at: datetime,
    input_tokens: int = 0,
    output_tokens: int = 0,
    write_1h: int = 0,
    write_5m: int = 0,
    read: int = 0,
    session_id: str | None = None,
    diagnostics: dict[str, object] | None = None,
    error_kind: str | None = None,
    fallback_served: bool = False,
) -> AiCallRecord:
    return AiCallRecord(
        route=route,
        requested_model=SONNET,
        served_model=SONNET,
        fallback_served=fallback_served,
        effort=Effort.low,
        prompt_version_shared="shared_v1",
        prompt_version_route=f"{route.value}_v1",
        attempts=(
            AttemptUsage(
                model=SONNET,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cache_write_1h_tokens=write_1h,
                cache_write_5m_tokens=write_5m,
                cache_read_tokens=read,
            ),
        ),
        stop_reason="end_turn",
        error_kind=error_kind,
        session_id=session_id,
        diagnostics=diagnostics,
        started_at=at,
    )


@pytest.fixture
async def container(
    migrated_db: Settings, manual_clock: ManualClock, fake_services: FakeWorld
) -> AsyncIterator[Container]:
    """The real ai wiring on a migrated database, Household and AdminNotices from the fakes."""
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    app.container.provide(Household, fake_services.services.household)
    app.container.provide(AdminNotices, fake_services.notices)
    yield app.container
    await app.container.db.close()


@pytest.fixture
def real_ledger(container: Container) -> Ledger:
    return container.get(Ledger)


def minutes(clock: ManualClock, n: int) -> datetime:
    return clock.now() + timedelta(minutes=n)
