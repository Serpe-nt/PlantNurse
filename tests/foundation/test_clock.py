from __future__ import annotations

import ast
import asyncio
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from plantnurse.clock import ManualClock, SystemClock, local_date, local_to_utc, to_local

from .conftest import START

SRC = Path(__file__).resolve().parents[2] / "src" / "plantnurse"


async def test_manual_clock_wakes_in_instant_order_then_fifo() -> None:
    clock = ManualClock(START)
    order: list[str] = []

    async def sleeper(name: str, seconds: float) -> None:
        await clock.sleep(seconds)
        order.append(name)

    tasks = [
        asyncio.create_task(sleeper("late", 30)),
        asyncio.create_task(sleeper("first-tie", 10)),
        asyncio.create_task(sleeper("early", 5)),
        asyncio.create_task(sleeper("second-tie", 10)),
    ]
    await asyncio.sleep(0)
    clock.advance(timedelta(seconds=4))
    await asyncio.sleep(0)
    assert order == []
    clock.advance(timedelta(seconds=60))
    await asyncio.gather(*tasks)
    assert order == ["early", "first-tie", "second-tie", "late"]
    assert clock.now() == START + timedelta(seconds=64)


async def test_sleep_until_past_returns_at_once_and_naive_is_refused() -> None:
    clock = ManualClock(START)
    await clock.sleep_until(START - timedelta(seconds=1))
    await clock.sleep(0)
    with pytest.raises(ValueError):
        await clock.sleep_until(datetime(2027, 1, 1))  # noqa: DTZ001
    with pytest.raises(ValueError):
        ManualClock(datetime(2027, 1, 1))  # noqa: DTZ001
    await SystemClock().sleep_until(datetime(2000, 1, 1, tzinfo=UTC))


def test_system_clock_is_aware_utc() -> None:
    assert SystemClock().now().utcoffset() == timedelta(0)


def test_zone_helpers_on_a_clock_change_day() -> None:
    zone = ZoneInfo("Europe/Berlin")
    # 2026-03-29: clocks go from 02:00 to 03:00; 2026-10-25: 03:00 back to 02:00.
    assert local_to_utc(date(2026, 3, 28), time(3, 30), zone) == datetime(
        2026, 3, 28, 2, 30, tzinfo=UTC
    )
    assert local_to_utc(date(2026, 3, 29), time(3, 30), zone) == datetime(
        2026, 3, 29, 1, 30, tzinfo=UTC
    )
    assert local_to_utc(date(2026, 10, 25), time(2, 30), zone) == datetime(
        2026, 10, 25, 0, 30, tzinfo=UTC
    )
    # A skipped time maps to the next valid minute, 03:00 CEST (QA round 5).
    for skipped in (time(2, 0), time(2, 30), time(2, 59)):
        assert local_to_utc(date(2026, 3, 29), skipped, zone) == datetime(
            2026, 3, 29, 1, 0, tzinfo=UTC
        )
    assert local_to_utc(date(2026, 3, 29), time(1, 59), zone) == datetime(
        2026, 3, 29, 0, 59, tzinfo=UTC
    )
    late = datetime(2026, 12, 2, 23, 30, tzinfo=UTC)
    assert local_date(late, zone) == date(2026, 12, 3)
    assert to_local(late, zone).hour == 0


_FORBIDDEN = {
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
    ("date", "today"),
    ("time", "time"),
}


def test_only_clock_py_reads_the_system_clock() -> None:
    offenders: list[str] = []
    for path in SRC.rglob("*.py"):
        if path.name == "clock.py" and path.parent == SRC:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = node.func.value
                owner_name = owner.id if isinstance(owner, ast.Name) else getattr(owner, "attr", "")
                if (owner_name, node.func.attr) in _FORBIDDEN:
                    offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert offenders == []
