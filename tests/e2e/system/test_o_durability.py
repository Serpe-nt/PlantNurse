"""Scenario O: durability. Crashes, a failing subscriber and a timed-out send, through the real outbox,
nudge store and release job; the app is dropped without its shutdown hooks (Harness.restart(crash=True)).

One morning, one household member after the other:
  1. a crash between the delivery to the first member and the one to the second: the second gets it after the
     restart, once, and the first is not sent it again;
  2. a crash right after a care entry commits: after the restart the other member's copy and the dossier are
     brought up to date from the outbox, with nothing recorded twice;
  3. a subscriber that fails once is retried by the outbox and then succeeds;
  4. a send that times out is recorded as uncertain and retried once.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from aiogram.methods import SendMessage
from sqlalchemy import select

from plantnurse.db.models.ai import DossierRow
from plantnurse.db.models.core import OutboxDeliveryRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import PlantIntelligence
from plantnurse.domain.enums import (
    CareKind,
    DeliveryState,
    NudgeKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
)
from plantnurse.domain.events import CareLoggedEvent
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.nudges import GustPayload, NudgeStore, UrgentAlerts
from plantnurse.domain.services import CareInput, CompletionInput, NewOccurrence
from tests.e2e.harness import Harness
from tests.e2e.system.helpers_2 import HarnessFactory, script_species, traffic_hash
from tests.fakes.household import seed_cycles

DAY1 = date(2026, 12, 1)


class Crash(BaseException):
    """The process dies here: not an Exception, so no handler of the application swallows it."""


def sends_to(h: Harness, chat: int, since: int = 0) -> list[Any]:
    return [c for c in h.session.calls[since:] if isinstance(c, SendMessage) and c.chat_id == chat]


async def delivery_states(h: Harness, kind: NudgeKind = NudgeKind.care_message) -> dict[int, Any]:
    store = h.container.get(NudgeStore)
    (nudge,) = [n for n in await store.nudges_on(DAY1, kind)][-1:]
    return {d.member_id: d for d in await store.deliveries(nudge.id)}


async def test_durability(e2e_factory: HarnessFactory) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_species(h)
        ids = await h.load_household(only=["monstera"])
        monstera = PlantId(ids["monstera"])
        # two waterings 7 days apart, the last 11 days ago: a watering today changes the plant's pattern
        await seed_cycles(
            h.services, "monstera", 1, 7, h.clock.now() - timedelta(days=11), clock=h.clock
        )
        tasks, care = h.services.tasks, h.services.care
        await h.advance_to(h.local(DAY1, 7, 30), exact=False)
        rotate = await tasks.create(
            SYSTEM,
            NewOccurrence(
                plant_id=monstera,
                kind=TaskKind.rotate,
                origin=TaskOrigin.recurrence,
                due_on=DAY1,
                earliest_on=DAY1 - timedelta(days=7),
                latest_on=DAY1,
                idempotency_key="e2e:o:rotate",
            ),
        )
        await h.advance_to(h.local(DAY1, 7, 59), exact=False)
        assert await h.care_message_pages(alex) == [] and await h.care_message_pages(anna) == []

        # 1. A crash between the first and the second member ---------------------------------------
        store = h.container.get(NudgeStore)
        calls = 0
        real_begin = store.begin_attempt

        async def dying_begin(delivery_id: Any) -> Any:
            nonlocal calls
            calls += 1
            if calls == 2:  # Alex's delivery is done; the process dies before Anna's starts
                raise Crash
            return await real_begin(delivery_id)

        store.begin_attempt = dying_begin
        await h.advance_to(
            h.local(DAY1, 8, 0), exact=False
        )  # the scheduler swallows the dying job's exit
        assert calls == 2  # Anna's delivery was reached and never started
        states = await delivery_states(h)
        assert states[ids["alex"]].state is DeliveryState.sent
        assert states[ids["anna"]].state is DeliveryState.pending  # never started
        assert await h.care_message_pages(anna) == []  # nothing reached her
        alex_pages = [m.text for m in await h.care_message_pages(alex)]
        assert alex_pages
        mark = len(h.session.calls)
        await h.restart(crash=True)
        states = await delivery_states(h)
        assert {d.state for d in states.values()} == {DeliveryState.sent}
        assert all(d.attempts == 1 for d in states.values())  # no second attempt for either of them
        assert sends_to(h, alex.telegram_id, mark) == []  # Alex is not sent it again
        assert (
            len(sends_to(h, anna.telegram_id, mark)) == len(await h.care_message_pages(anna)) >= 1
        )
        assert [m.text for m in await h.care_message_pages(anna)] == alex_pages  # the same message
        assert [m.text for m in await h.care_message_pages(alex)] == alex_pages

        # 2. A crash right after a care entry commits --------------------------------------------------
        tasks, care = h.services.tasks, h.services.care  # the services of the new process
        intelligence = h.container.get(PlantIntelligence)
        text_before = (await intelligence.dossier_text(monstera)).text
        (stored_before,) = await h.query(select(DossierRow).where(DossierRow.plant_id == monstera))
        actor = await h.actor_of(alex)
        revision = (await h.services.inventory.plant(monstera)).care_state_revision
        assert "done by" not in "\n".join(m.text for m in await h.care_message_pages(anna))
        await tasks.complete(
            actor,
            rotate.id,
            revision,
            CompletionInput(response=TaskResponse.done),
            operation_id=OperationId("o:rotate"),
        )
        await care.log_care(actor, monstera, CareInput(kind=CareKind.water))
        # committed, with its events in the outbox and nothing dispatched yet: the process dies right here.
        # The premise: neither Anna's copy nor the dossier has seen it.
        assert "done by" not in "\n".join(m.text for m in await h.care_message_pages(anna))
        (unchanged,) = await h.query(select(DossierRow).where(DossierRow.plant_id == monstera))
        assert unchanged.inputs_hash == stored_before.inputs_hash and unchanged.text == text_before
        await h.restart(crash=True)
        copy = "\n".join(m.text for m in await h.care_message_pages(anna))
        assert "Monstera</b> - done by Alex" in copy  # Anna's copy shows it
        assert "Monstera</b> - done by Alex" in "\n".join(
            m.text for m in await h.care_message_pages(alex)
        )
        (fresh,) = await h.query(select(DossierRow).where(DossierRow.plant_id == monstera))
        assert fresh.inputs_hash != stored_before.inputs_hash and fresh.text != text_before
        intelligence = h.container.get(PlantIntelligence)
        assert (
            await intelligence.dossier_text(monstera)
        ).text == fresh.text  # rebuilt by the event, not on read
        rotations = [
            r for r in await h.care_rows("monstera", CareKind.rotate) if r.voided_at is None
        ]
        waterings = [
            r for r in await h.care_rows("monstera", CareKind.water) if r.voided_at is None
        ]
        assert (
            len(rotations) == 1 and len(waterings) == 3
        )  # two seeded, one now: nothing recorded twice

        # 3. A subscriber that fails once is retried ---------------------------------------------------------
        care = h.services.care
        seen: list[int] = []

        async def flaky(event: CareLoggedEvent) -> None:
            seen.append(int(event.entry_id))
            if len(seen) == 1:
                raise RuntimeError("fails once")

        h.container.events.subscribe(CareLoggedEvent, "e2e.flaky", flaky)
        await care.log_care(actor, monstera, CareInput(kind=CareKind.mist))
        await h.settle()
        assert len(seen) == 1  # tried, failed, waiting out its backoff
        (row,) = await h.query(
            select(OutboxDeliveryRow).where(OutboxDeliveryRow.subscriber == "e2e.flaky")
        )
        assert row.state == "pending" and row.attempts == 1 and row.last_error == "RuntimeError"
        h.clock.advance(timedelta(seconds=2))
        await h.settle()
        assert seen == [seen[0], seen[0]]  # the same event, twice
        (row,) = await h.query(
            select(OutboxDeliveryRow).where(OutboxDeliveryRow.subscriber == "e2e.flaky")
        )
        assert row.state == "done" and row.attempts == 2 and row.last_error is None
        failed = await h.query(select(OutboxDeliveryRow).where(OutboxDeliveryRow.state == "failed"))
        assert failed == []  # and nothing else is stuck

        # 4. A send that times out is recorded uncertain and retried once --------------------------------------------
        h.session.script_timeout(SendMessage, chat_id=anna.telegram_id)
        mark = len(h.session.calls)
        await h.container.get(UrgentAlerts).raise_alert(
            "e2e:o:gust",
            *(await _gust(h, monstera)),
        )
        await h.tick()
        alert_states = await delivery_states(h, NudgeKind.urgent_alert)
        assert alert_states[ids["alex"]].state is DeliveryState.sent
        assert alert_states[ids["anna"]].state is DeliveryState.uncertain
        assert alert_states[ids["anna"]].attempts == 1
        assert [m for m in anna.received() if "gust" in m.text.lower()] == []  # nothing arrived
        h.clock.advance(timedelta(seconds=61))  # DEFAULTS.nudge_retry_delay
        await h.tick()
        alert_states = await delivery_states(h, NudgeKind.urgent_alert)
        assert (
            alert_states[ids["anna"]].state is DeliveryState.sent
            and alert_states[ids["anna"]].attempts == 2
        )
        assert alert_states[ids["alex"]].attempts == 1  # Alex was told once
        assert len(sends_to(h, anna.telegram_id, mark)) == 2  # the timed-out try and the retry
        await h.advance_by(timedelta(minutes=10))  # and it is final: no third attempt
        alert_states = await delivery_states(h, NudgeKind.urgent_alert)
        assert alert_states[ids["anna"]].attempts == 2
        h.assert_logs_clean_of_members()
        h.assert_private_only()
        print("TRAFFIC O", traffic_hash(h))


async def _gust(h: Harness, plant: PlantId) -> tuple[Any, tuple[PlantId, ...], Any]:
    from plantnurse.domain.enums import UrgentAlertKind

    return UrgentAlertKind.gust, (plant,), GustPayload(max_gust_ms=20.0, first_hour=h.clock.now())
