"""Acceptance 9 and 10: the per-turn chat invariant and the monthly read-ratio warning, both from the ledger."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from plantnurse.ai.cache_watch import CacheWatch, TurnUsage, violations
from plantnurse.ai.ledger import Ledger
from plantnurse.clock import ManualClock
from plantnurse.container import Container
from plantnurse.domain.ai import LedgerQueries
from plantnurse.domain.enums import Route
from tests.ai.hardening.conftest import minutes, record
from tests.fakes.plugin_core import FakeWorld

INVARIANT = "chat cache invariant violated"
RATIO = "cache read ratio below its expected minimum"


def messages(caplog: pytest.LogCaptureFixture, text: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == text]


def turn(**kw: int) -> TurnUsage:
    base = {"input_tokens": 100, "output_tokens": 200, "write_5m": 0, "write_1h": 0, "read": 0}
    from datetime import UTC, datetime

    return TurnUsage(started_at=datetime(2026, 12, 3, tzinfo=UTC), **{**base, **kw})


def test_the_rule_in_isolation() -> None:
    first = turn(write_1h=2000)
    assert violations(first, None) == ()
    assert violations(turn(), None) == ("first_turn_wrote_no_1h_entry",)
    healthy = turn(read=2000, write_1h=300)
    assert violations(healthy, first) == ()
    assert violations(turn(read=0, write_1h=2300), first) == (
        "read_below_previous_prompt",
        "wrote_most_of_the_prompt",
    )
    # turn 2 needs only the system entry read; from turn 3 on the whole previous prompt
    assert violations(turn(read=1500, write_1h=100), first, 2) == ()
    assert violations(turn(read=1500, write_1h=100), first, 3) == ("read_below_previous_prompt",)
    assert violations(turn(read=0, write_1h=100), first, 2) == ("read_below_previous_prompt",)


@pytest.fixture
def watch(container: Container) -> CacheWatch:
    return container.get(CacheWatch)


async def test_a_healthy_session_logs_nothing(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        for n, (read, write) in enumerate([(0, 2000), (2000, 300), (2300, 280)]):
            await real_ledger.record_call(
                record(
                    at=minutes(manual_clock, n),
                    read=read,
                    write_1h=write,
                    input_tokens=60,
                    session_id="s1",
                )
            )
    assert not messages(caplog, INVARIANT)
    month = manual_clock.now().strftime("%Y-%m")
    assert await watch.counts(month) == (3, 0)


async def test_a_session_shaped_like_the_live_measurement_logs_no_warning(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Measured live: reads 2075 / 2349 / 2881 / 3198, prompts 2507 / 2885 / 3202 / 3449; turn 2 reports a
    "messages_changed" miss (the previous answer is replayed without its thinking), turns 3 and 4 none."""
    miss: dict[str, object] = {
        "cache_miss_reason": {"type": "messages_changed", "cache_missed_input_tokens": 408}
    }
    turns: list[tuple[int, int, dict[str, object] | None]] = [
        (2075, 400, None),
        (2349, 504, miss),
        (2881, 290, None),
        (3198, 220, None),
    ]
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        for n, (read, write, diagnostics) in enumerate(turns):
            await real_ledger.record_call(
                record(
                    at=minutes(manual_clock, n),
                    read=read,
                    write_1h=write,
                    input_tokens=32 - (n > 1),
                    session_id="live",
                    diagnostics=diagnostics,
                )
            )
    assert not messages(caplog, INVARIANT)
    assert await watch.counts(manual_clock.now().strftime("%Y-%m")) == (4, 0)


async def test_a_turn_three_that_misses_still_warns_with_its_diagnostics(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    miss: dict[str, object] = {"cache_miss_reason": {"type": "system_changed"}}
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        for n, (read, write, diagnostics) in enumerate(
            [
                (0, 2400, None),
                (2300, 500, None),
                (2300, 900, miss),
            ]  # turn 3 reads less than turn 2 cached
        ):
            await real_ledger.record_call(
                record(
                    at=minutes(manual_clock, n),
                    read=read,
                    write_1h=write,
                    input_tokens=30,
                    session_id="s5",
                    diagnostics=diagnostics,
                )
            )
    (warning,) = messages(caplog, INVARIANT)
    assert warning.__dict__["reasons"] == ["read_below_previous_prompt"]
    assert "system_changed" in warning.__dict__["diagnostics"]


async def test_a_turn_two_with_no_cache_read_logs_one_warning_with_the_diagnostics(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    diagnostics: dict[str, object] = {"type": "diverged", "where": "system"}
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        await real_ledger.record_call(
            record(at=minutes(manual_clock, 0), write_1h=2000, session_id="s2")
        )
        await real_ledger.record_call(
            record(
                at=minutes(manual_clock, 1),
                write_1h=2300,
                input_tokens=60,
                session_id="s2",
                diagnostics=diagnostics,
            )
        )
    (warning,) = messages(caplog, INVARIANT)
    assert "read_below_previous_prompt" in warning.__dict__["reasons"]
    assert (
        "diverged" in warning.__dict__["diagnostics"]
        and "system" in warning.__dict__["diagnostics"]
    )
    assert warning.__dict__["session_id"] == "s2"
    assert await watch.counts(manual_clock.now().strftime("%Y-%m")) == (2, 1)


async def test_a_fallback_served_or_failed_row_is_not_checked(
    real_ledger: Ledger, watch: CacheWatch, manual_clock: ManualClock
) -> None:
    await real_ledger.record_call(
        record(at=minutes(manual_clock, 0), input_tokens=900, session_id="s3", fallback_served=True)
    )
    await real_ledger.record_call(
        record(at=minutes(manual_clock, 1), session_id="s3", error_kind="unavailable")
    )
    assert await watch.counts(manual_clock.now().strftime("%Y-%m")) == (0, 0)


async def test_a_gap_longer_than_the_cache_lifetime_is_not_held_against_the_turn(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        await real_ledger.record_call(
            record(at=minutes(manual_clock, 0), write_1h=2000, session_id="s4")
        )
        await real_ledger.record_call(
            record(at=minutes(manual_clock, 90), write_1h=2300, input_tokens=60, session_id="s4")
        )
    assert not messages(caplog, INVARIANT)


async def _calls(ledger: Ledger, clock: ManualClock, n: int, route: Route = Route.chat) -> None:
    """n calls with 1,000 prompt tokens each, 300 of them read (ratio 0.3)."""
    for i in range(n):
        await ledger.record_call(record(route, at=minutes(clock, i), input_tokens=700, read=300))


async def test_chat_reading_a_third_over_25_calls_warns_once_and_a_second_check_adds_nothing(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        await _calls(real_ledger, manual_clock, 25)
        assert await watch.check_ratios() == ()
    (warning,) = messages(caplog, RATIO)
    assert warning.__dict__["route"] == "chat" and warning.__dict__["calls"] >= 20
    assert warning.__dict__["expected_min"] == 0.6


async def test_once_the_warning_marker_is_set_a_call_makes_no_ledger_query_or_household_call(
    container: Container,
    real_ledger: Ledger,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
) -> None:
    for i in range(25):
        await real_ledger.record_call(
            record(Route.weekly_review, at=minutes(manual_clock, i), input_tokens=1000)
        )
    state = container.state_for("ai")
    async with container.db.session() as session:
        assert await state.get(session, "cache_warning:2026-12:weekly_review") is not None
    seen: list[str] = []
    household, queries = fake_services.services.household, container.get(LedgerQueries)
    for owner, name in (
        (household, "settings"),
        (household, "time_zone"),
        (queries, "cache_warnings"),
        (queries, "month_to_date_spend"),
    ):
        real = getattr(owner, name)

        def counted(*a: Any, _real: Any = real, _name: str = name, **kw: Any) -> Any:
            seen.append(_name)
            return _real(*a, **kw)

        setattr(owner, name, counted)
    await real_ledger.record_call(
        record(Route.weekly_review, at=minutes(manual_clock, 30), input_tokens=1000)
    )
    assert "cache_warnings" not in seen and "time_zone" not in seen
    await real_ledger.record_call(
        record(Route.chat, at=minutes(manual_clock, 31), input_tokens=900)
    )
    assert "cache_warnings" in seen  # another route has no marker yet, so it is still checked


async def test_ten_calls_log_nothing(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        await _calls(real_ledger, manual_clock, 10)
        assert await watch.check_ratios() == ()
    assert not messages(caplog, RATIO)


async def test_the_warning_comes_again_in_the_next_month(
    real_ledger: Ledger,
    watch: CacheWatch,
    manual_clock: ManualClock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from datetime import timedelta

    with caplog.at_level(logging.WARNING, logger="plantnurse.ai.cache_watch"):
        await _calls(real_ledger, manual_clock, 25)
        manual_clock.advance(timedelta(days=40))
        await _calls(real_ledger, manual_clock, 25)
    assert len(messages(caplog, RATIO)) == 2
