"""Polling through the real loop: heartbeat and the 409 conflict end (section 6; the app owns the loop)."""

from __future__ import annotations

import asyncio
from typing import Any

from aiogram.methods import GetUpdates

from tests.bot.conftest import ADMIN, Harness
from tests.fakes.telegram import conflict


async def test_a_successful_get_updates_records_the_heartbeat(harness: Harness) -> None:
    h = harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    snapshot = h.app.container.heartbeats.snapshot()
    assert snapshot.polling_at is not None and snapshot.polling_at <= h.clock.now()
    assert not snapshot.offline


async def test_a_polling_conflict_ends_the_loop_with_an_error(
    make_harness: Any, caplog: Any
) -> None:
    h: Harness = await make_harness()
    h.session.script_error(GetUpdates, conflict(), times=100)
    for _ in range(100):
        if "polling" in h.app.ended:
            break
        await asyncio.sleep(0.02)
    assert h.app.ended == ["polling"]
    assert any("polling conflict" in r.getMessage() for r in caplog.records)
