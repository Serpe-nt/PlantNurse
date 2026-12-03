"""Acceptance 12: the soft threshold emits once a month, the subscriber reaches the admin-notice entry point
once, no threshold means no event, and ai imports no Telegram code."""

from __future__ import annotations

import ast
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from plantnurse.ai.ledger import Ledger
from plantnurse.ai.spend import SpendWatch
from plantnurse.clock import ManualClock
from plantnurse.container import Container
from plantnurse.db.models.core import OutboxRow
from plantnurse.domain.ai import LedgerQueries
from plantnurse.domain.enums import AdminNoticeKind, Route
from plantnurse.domain.events import SettingsChangedEvent
from plantnurse.domain.nudges import SpendThresholdPayload
from plantnurse.domain.services import SettingsUpdate
from plantnurse.events import emit
from tests.ai.hardening.conftest import record
from tests.fakes.plugin_core import FakeWorld

THRESHOLD = Decimal("0.05")


async def spend(ledger: Ledger, clock: ManualClock, micros: int) -> None:
    """A call costing exactly `micros` (Sonnet output is 10 micro-dollars a token)."""
    await ledger.record_call(record(Route.router, at=clock.now(), output_tokens=micros // 10))


async def set_threshold(world: FakeWorld, value: Decimal | None) -> None:
    await world.services.household.update_settings(
        await world.admin(), SettingsUpdate(spend_soft_threshold_usd=value)
    )


async def events(container: Container) -> list[Any]:
    async with container.db.session() as session:
        rows = (
            await session.execute(
                select(OutboxRow).where(OutboxRow.event_type == "spend_threshold_crossed")
            )
        ).scalars()
        return [r.payload for r in rows]


class Notices:
    """Counts the calls the subscriber makes to the admin-notice entry point of the fake."""

    def __init__(self, world: FakeWorld) -> None:
        self.calls: list[tuple[str, AdminNoticeKind, SpendThresholdPayload]] = []
        real = world.notices.notice

        async def notice(key: str, kind: AdminNoticeKind, payload: Any) -> Any:
            self.calls.append((key, kind, payload))
            return await real(key, kind, payload)

        world.notices.notice = notice  # type: ignore[method-assign]


async def test_crossing_the_threshold_emits_once_and_the_subscriber_raises_one_notice(
    container: Container, real_ledger: Ledger, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    notices = Notices(fake_services)
    await set_threshold(fake_services, THRESHOLD)
    await spend(real_ledger, manual_clock, 30_000)  # $0.03: below
    assert await events(container) == []
    await spend(real_ledger, manual_clock, 30_000)  # $0.06: crossed
    assert len(await events(container)) == 1
    await spend(real_ledger, manual_clock, 30_000)  # more spend, same month
    await container.events.drain()
    assert len(await events(container)) == 1
    ((key, kind, payload),) = notices.calls
    assert key == "spend_threshold:2026-12" and kind is AdminNoticeKind.spend_threshold
    assert payload.month == "2026-12" and payload.threshold_usd == THRESHOLD
    assert payload.spend_usd == Decimal("0.06")


async def test_the_next_month_can_emit_again(
    container: Container, real_ledger: Ledger, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    notices = Notices(fake_services)
    await set_threshold(fake_services, THRESHOLD)
    await spend(real_ledger, manual_clock, 60_000)
    manual_clock.advance(timedelta(days=31))
    await spend(real_ledger, manual_clock, 10_000)  # a new month, below
    assert len(await events(container)) == 1
    await spend(real_ledger, manual_clock, 60_000)
    await container.events.drain()
    assert len(await events(container)) == 2
    assert [c[0] for c in notices.calls] == ["spend_threshold:2026-12", "spend_threshold:2027-01"]


async def test_no_threshold_means_no_event_even_after_heavy_spend(
    container: Container, real_ledger: Ledger, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    await set_threshold(fake_services, None)
    await spend(real_ledger, manual_clock, 5_000_000)
    assert await events(container) == []
    assert await container.get(SpendWatch).check() is False


async def test_setting_the_threshold_below_current_spend_emits_when_the_setting_changes(
    container: Container, real_ledger: Ledger, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    await spend(real_ledger, manual_clock, 80_000)
    assert await events(container) == []
    await set_threshold(fake_services, THRESHOLD)
    async with (
        container.db.transaction() as session
    ):  # what Household writes when the setting changes
        await emit(
            session,
            SettingsChangedEvent(
                occurred_at=manual_clock.now(), fields=("spend_soft_threshold_usd",), revision=2
            ),
        )
    await container.events.drain()
    assert len(await events(container)) == 1


async def test_once_the_months_marker_is_set_a_call_makes_no_household_or_ledger_query(
    container: Container, real_ledger: Ledger, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    await set_threshold(fake_services, THRESHOLD)
    await spend(real_ledger, manual_clock, 60_000)  # crossed: the marker is set
    assert len(await events(container)) == 1
    seen: list[str] = []
    household, queries = fake_services.services.household, container.get(LedgerQueries)
    for owner, name in (
        (household, "settings"),
        (household, "time_zone"),
        (queries, "month_to_date_spend"),
    ):
        real = getattr(owner, name)

        def counted(*a: Any, _real: Any = real, _name: str = name, **kw: Any) -> Any:
            seen.append(_name)
            return _real(*a, **kw)

        setattr(owner, name, counted)
    await spend(real_ledger, manual_clock, 10_000)  # the second call in the month
    assert seen == []
    assert len(await events(container)) == 1
    manual_clock.advance(timedelta(days=31))  # a new month: the full check runs again
    await spend(real_ledger, manual_clock, 10_000)
    assert "month_to_date_spend" in seen


async def test_a_failed_emit_does_not_silence_the_month(
    container: Container,
    real_ledger: Ledger,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from plantnurse.events import emit as real_emit

    calls: list[Any] = []

    async def flaky(session: Any, event: Any) -> Any:
        calls.append(event)
        if len(calls) == 1:
            raise RuntimeError("outbox down")
        return await real_emit(session, event)

    monkeypatch.setattr("plantnurse.ai.spend.emit", flaky)
    await set_threshold(fake_services, THRESHOLD)
    watch = container.get(SpendWatch)
    # the ledger logs the failing observer and goes on; the marker rolled back with the transaction
    await spend(real_ledger, manual_clock, 60_000)
    assert await events(container) == []
    assert await watch.check() is True  # the same month still emits, once
    assert await watch.check() is False
    assert len(await events(container)) == 1


def test_ai_imports_no_telegram_code() -> None:
    root = Path(__file__).resolve().parents[3] / "src" / "plantnurse" / "ai"
    offenders = []
    for path in root.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            offenders += [
                f"{path.name}: {n}"
                for n in names
                if n.split(".")[0] in {"aiogram", "telegram"} or n.startswith("plantnurse.bot")
            ]
    assert offenders == []


@pytest.mark.parametrize("job", ["ai.spend_check", "ai.cache_watch"])
def test_the_jobs_and_subscribers_are_registered(container: Container, job: str) -> None:
    assert container.jobs.get(job)
    assert {"ai.spend_notice", "ai.spend_settings"} <= set(container.events.subscribers())
