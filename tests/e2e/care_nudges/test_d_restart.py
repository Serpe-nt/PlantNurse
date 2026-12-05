"""Scenario D: a restart at 11:30 after a missed 06:00 (T52a).

The app is up at 06:00 but never ticked (a crash before the scheduler's first tick), then restarted at 11:30:
the evaluation, the plan and the care message each happen exactly once that day, and nothing repeats later.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from aiogram.methods import SendMessage

from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import DecisionAction, DeliveryState, NudgeKind, NudgeState
from plantnurse.domain.ids import PlantId
from plantnurse.domain.nudges import NudgeStore
from tests.e2e.care_nudges.helpers_1 import (
    decisions_on,
    job_runs,
    outbox_events,
    print_traffic,
    script_decisions,
    script_species,
    sends_to,
)
from tests.e2e.harness import Harness
from tests.fakes.household import seed_cycles

DAY1 = date(2026, 12, 1)


async def test_d_restart_after_missed_morning(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_species(h)
        script_decisions(h, DecisionAction.water)
        ids = await h.load_household(only=["monstera", "fern", "unknown_plant"])
        monstera = PlantId(ids["monstera"])
        await seed_cycles(
            h.services, "monstera", 3, 7, h.clock.now() - timedelta(days=7), clock=h.clock
        )
        # 06:00 and the app is up, but no scheduler tick has happened: a dry reading opens a must-do
        # watering for today, so the day is a care day once the morning has run.
        async with h.miniapp(alex) as api:
            reading = await api.post(
                f"/api/plants/{monstera}/readings",
                json={"check_kind": "finger_depth", "level": "dry", "operation_id": "web:d-dry"},
            )
        assert reading.status_code == 200 and reading.json()["meaning"] == "ready"
        assert await job_runs(h, "engine.evaluate", DAY1) == []
        assert await h.care_messages(DAY1) == []

        mark = len(h.session.calls)
        await h.restart(crash=True, at=h.local(DAY1, 11, 30))  # one tick at once: the catch-up

        # the evaluation, planning and escalation ran once each, late, with an ok outcome
        for name in ("engine.evaluate", "engine.plan"):
            runs = await job_runs(h, name, DAY1)
            assert len(runs) == 1 and runs[0].outcome.value == "ok", name
            assert runs[0].started_at >= h.local(DAY1, 11, 30)
        assert len(await outbox_events(h, "evaluation_completed")) == 1
        decisions = [d for d in await decisions_on(h, DAY1) if d.superseded_at is None]
        assert sorted({d.plant_id for d in decisions}) == sorted(
            ids[k] for k in ids if k in ("monstera", "fern", "unknown_plant")
        )

        await h.advance_by(timedelta(seconds=DEFAULTS.tick_seconds))  # the scheduler's next tick
        # one care message, released at once at catch-up (not held for 08:00 tomorrow)
        messages = await h.care_messages(DAY1)
        assert len(messages) == 1 and messages[0].kind is NudgeKind.care_message
        assert messages[0].state is NudgeState.released
        store = h.container.get(NudgeStore)
        deliveries = await store.deliveries(messages[0].id)
        assert sorted(d.member_id for d in deliveries) == sorted([ids["alex"], ids["anna"]])
        assert all(d.state is DeliveryState.sent and d.attempts == 1 for d in deliveries)
        assert all(
            h.local(DAY1, 11, 30) <= d.sent_at < h.local(DAY1, 12, 0)
            for d in deliveries
            if d.sent_at
        )
        sent_counts = {}
        for member in (alex, anna):
            pages = await h.care_message_pages(member, DAY1)
            assert pages and "Monstera</b> - water" in "\n".join(p.text for p in pages)
            sent_counts[member.name] = len(sends_to(h, member, mark))
            assert sent_counts[member.name] == len(pages)  # one send per page, no duplicates

        # later the same day, and after a second (clean) restart, nothing is repeated
        await h.advance_to(h.local(DAY1, 15, 0))
        await h.restart(at=h.local(DAY1, 16, 0))
        await h.advance_to(h.local(DAY1, 21, 0))
        for name in ("engine.evaluate", "engine.plan"):
            assert len(await job_runs(h, name, DAY1)) == 1
        assert len(await outbox_events(h, "evaluation_completed")) == 1
        assert len(await h.care_messages(DAY1)) == 1
        for member in (alex, anna):
            care_sends = [
                c
                for c in sends_to(h, member, mark)
                if isinstance(c, SendMessage) and "Monstera" in (c.text or "")
            ]
            assert len(care_sends) == sent_counts[member.name]
        h.assert_private_only()
        print_traffic(h, "test_d_restart_after_missed_morning")
