"""Scenario V: failure isolation (C11; release item 12)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, timedelta
from typing import Any

from sqlalchemy import select

from plantnurse.db.models.engine import DecisionRow, JobRunRow
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    DecisionAction,
    DecisionSource,
    Drainage,
    GrowingMedium,
    NudgeKind,
    NudgeState,
    PotSize,
    TaskKind,
    UrgentAlertKind,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.nudges import CareMessageContent, UrgentAlertContent
from plantnurse.domain.services import NewPlant
from tests.e2e.care_nudges.helpers_2 import (
    jump_to,
    nudges,
    open_items,
    pid,
    seed_healthy,
    sent_on,
    show_traffic,
    world,
)
from tests.e2e.harness import Harness

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY1, DAY2 = date(2026, 12, 1), date(2026, 12, 2)


async def test_one_failing_plant_blocks_nobody_and_frost_does_not_wait(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera", "sansevieria", "basil"]) as h:
        monstera, sansevieria, basil = (pid(h, k) for k in ("monstera", "sansevieria", "basil"))
        # an error in code, for the sansevieria only, from now on (the real engine, a fault injected)
        engine: Any = h.container.get(Engine)
        original = engine._evaluate

        async def evaluate(plant_id: PlantId, *args: Any, **kwargs: Any) -> Any:
            if plant_id == sansevieria:
                raise RuntimeError("a bug in code")
            return await original(plant_id, *args, **kwargs)

        engine._evaluate = evaluate
        await seed_healthy(h, "monstera")  # its watering is due Tue 1 Dec: Wed 2 Dec is a care day
        await h.advance_by(
            timedelta(hours=1)
        )  # the first sync and the first evaluation, the fault in place

        # the frost alert of that first sync is not held up by the failing evaluation of the same tick:
        # both members have it, sent before that run finished, and the failing plant blocked nobody
        first = await h.query(
            select(JobRunRow).where(JobRunRow.run_key == f"engine.evaluate:{DAY1}")
        )
        assert (
            len(first) == 1 and first[0].outcome.value == "ok" and first[0].finished_at is not None
        )
        frost1 = [
            a
            for a in await nudges(h, NudgeKind.urgent_alert, DAY1)
            if isinstance(a.content, UrgentAlertContent)
            and a.content.payload.kind is UrgentAlertKind.frost
        ]
        assert len(frost1) == 1 and frost1[0].plant_id == basil
        sent1 = await sent_on(h, NudgeKind.urgent_alert, DAY1)
        assert set(sent1) == {h.alex.telegram_id, h.anna.telegram_id}
        assert all(t <= first[0].finished_at.replace(tzinfo=UTC) for t in sent1.values())
        day1 = {
            d.plant_id: d
            for d in await h.query(select(DecisionRow).where(DecisionRow.local_date == DAY1))
            if d.superseded_at is None
        }
        assert day1[sansevieria].source is DecisionSource.failure_default
        assert {day1[monstera].source, day1[basil].source} == {DecisionSource.fallback}
        await jump_to(h, h.local(DAY2, 3, 59))
        await h.advance_to(h.local(DAY2, 8, 5))

        # the frost alert for the balcony went out when the forecast first showed the cold night (the
        # world's first sync, 06:00 local: quiet hours), not at the end of quiet hours; the same cold night
        # seen again by the next sync raised nothing new
        frost = [
            a
            for d in (DAY1, DAY2)
            for a in await nudges(h, NudgeKind.urgent_alert, d)
            if isinstance(a.content, UrgentAlertContent)
            and a.content.payload.kind is UrgentAlertKind.frost
        ]
        assert len(frost) == 1 and frost[0].local_date == DAY1, "one alert for the cold night"
        assert frost[0].plant_id == basil and frost[0].state is NudgeState.released
        sent = await sent_on(h, NudgeKind.urgent_alert, DAY1)
        assert set(sent) == {h.alex.telegram_id, h.anna.telegram_id}
        assert (
            h.local(DAY1, 6, 0).astimezone(UTC)
            <= min(sent.values())
            < h.local(DAY1, 7, 0).astimezone(UTC)
        )  # quiet hours end at 07:00
        run = await h.query(select(JobRunRow).where(JobRunRow.run_key == f"engine.evaluate:{DAY2}"))
        assert len(run) == 1 and run[0].outcome.value == "ok"

        # the failing plant has the guarded default, flagged; the others were evaluated normally
        decisions = await h.query(select(DecisionRow).where(DecisionRow.local_date == DAY2))
        by_plant = {d.plant_id: d for d in decisions if d.superseded_at is None}
        failed = by_plant[sansevieria]
        assert (
            failed.source is DecisionSource.failure_default
            and failed.failure_kind == "RuntimeError"
        )
        assert failed.action is DecisionAction.check_first
        every = await h.query(select(DecisionRow).order_by(DecisionRow.id))
        for other in (
            monstera,
            basil,
        ):  # their latest decisions are the estimator's, never the default
            mine = [d for d in every if d.plant_id == other]
            assert mine and all(d.failure_kind is None for d in mine)
            assert mine[-1].source is DecisionSource.fallback
        advice = await h.container.get(Engine).guarded_advice(sansevieria)
        assert advice.action is DecisionAction.check_first
        # ... and the care message of the day went out for everybody, with its check
        (message,) = await nudges(h, NudgeKind.care_message, DAY2)
        assert message.state is NudgeState.released
        assert set(await sent_on(h, NudgeKind.care_message, DAY2)) == {
            h.alex.telegram_id,
            h.anna.telegram_id,
        }
        content = message.content
        assert isinstance(content, CareMessageContent)
        held = {
            i.occurrence_id: i.kind for g in (*content.trouble, *content.rooms) for i in g.items
        }
        (watering,) = await open_items(h, "monstera", TaskKind.water)
        assert held[watering.id] is TaskKind.water
        checks = await open_items(h, "sansevieria", TaskKind.check)
        assert checks and all(c.id in held for c in checks)

        # a plant added after planning is evaluated at once, and the day's message is not reopened
        newcomer = await h.services.inventory.create_plant(
            await h.admin_actor(),
            NewPlant(
                room_id=RoomId(h.ids["living_room"]),
                nickname="Newcomer",
                species_key=None,
                species_name=None,
                medium=GrowingMedium.soil,
                pot_size=PotSize.small,
                drainage=Drainage.yes,
            ),
        )
        await h.settle()
        decisions = await h.query(select(DecisionRow).where(DecisionRow.plant_id == newcomer.id))
        assert [d.local_date for d in decisions] == [DAY2], (
            "evaluated at once, not at the next 06:00"
        )
        assert (
            decisions[0].source is DecisionSource.fallback
            and decisions[0].action is DecisionAction.check_first
        )
        assert len(await nudges(h, NudgeKind.care_message, DAY2)) == 1
        await show_traffic(h, "v_isolation")
