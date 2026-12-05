"""Scenario K: new plants (T52a, care-rules.md 2.2, 2.4, 4.1, 4.6)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CareOrigin,
    CheckKind,
    DecisionAction,
    LastWateringBand,
    ReadingLevel,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import ReadingInput
from tests.e2e.care_nudges.helpers_1 import (
    decisions_on,
    new_plant,
    print_traffic,
    script_decisions,
    script_species,
)
from tests.e2e.harness import Harness

DAY1 = date(2026, 12, 1)
WATERING_RELATED = {TaskKind.water, TaskKind.refill, TaskKind.check, TaskKind.reservoir_check}


async def test_k_new_plants(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        script_species(h)
        script_decisions(
            h, DecisionAction.water
        )  # the AI would water everything; the guards decide
        ids = await h.load_household(only=["monstera", "unknown_plant"])
        monstera, unknown = PlantId(ids["monstera"]), PlantId(ids["unknown_plant"])
        twin = await new_plant(h, "Twin", "monstera deliciosa")  # reported 3 days ago
        twin_b = await new_plant(
            h, "Twin B", "monstera deliciosa"
        )  # the same plant, reported 14 days ago
        alex = await h.actor_of(h.alex)
        care, tasks, engine = h.services.care, h.services.tasks, h.container.get(Engine)
        now = h.clock.now()

        # 1. nothing on record: no entry, no cycle; the intake answers
        assert await care.log_intake_watering(alex, unknown, LastWateringBand.unknown) is None
        entry = await care.log_intake_watering(alex, monstera, LastWateringBand.about_week)
        twin_entry = await care.log_intake_watering(alex, twin, LastWateringBand.few_days)
        assert entry is not None and twin_entry is not None
        assert await care.log_intake_watering(alex, twin_b, LastWateringBand.longer) is not None
        await h.advance_to(h.local(DAY1, 6, 30))  # the morning evaluation

        # 2. the unknown plant: no invented care, its first action is a check
        assert await h.care_rows("unknown_plant") == []
        assert (await care.care_cycle(unknown)).started_by is None
        assert await care.last_watering(unknown, include_intake=True) is None
        assert (await engine.estimate(unknown)).ready_on is None  # no date invented from nothing
        related = [o for o in await tasks.open_for_plant(unknown) if o.kind in WATERING_RELATED]
        assert related and all(o.kind is TaskKind.check for o in related)
        assert min(related, key=lambda o: o.due_on).origin is TaskOrigin.first_check
        advice = await engine.guarded_advice(unknown)
        assert advice.action is DecisionAction.check_first and advice.check_kind is not None

        # 3. "about a week ago": one approximate entry from intake, no cycle, still a check first
        rows = await h.care_rows("monstera")
        assert len(rows) == 1
        assert rows[0].kind is CareKind.water and rows[0].approximate is True
        assert rows[0].origin is CareOrigin.intake and rows[0].voided_at is None
        assert rows[0].happened_at == now - timedelta(days=7)
        assert (await care.care_cycle(monstera)).started_by is None  # starts no cycle
        assert await care.last_watering(monstera) is None  # not care done in the app
        reported = await care.last_watering(monstera, include_intake=True)
        assert reported is not None and reported.id == entry.id
        related = [o for o in await tasks.open_for_plant(monstera) if o.kind in WATERING_RELATED]
        assert related and all(o.kind is TaskKind.check for o in related)
        assert min(related, key=lambda o: o.due_on).origin is TaskOrigin.first_check
        advice = await engine.guarded_advice(monstera)
        assert (
            advice.action is DecisionAction.check_first
            and advice.check_kind is CheckKind.finger_depth
        )
        decision = next(
            d
            for d in await decisions_on(h, DAY1)
            if d.plant_id == monstera and d.superseded_at is None
        )
        assert (
            decision.proposed_action is DecisionAction.water
        )  # the AI's wish, held back by the guard
        assert decision.action is DecisionAction.check_first

        # 4. its only reading so far counts as current, although no cycle exists
        recorded = await care.record_reading(
            await h.actor_of(h.anna),
            monstera,
            ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.dry),
        )
        reading = recorded.reading
        cycle = await care.care_cycle(monstera)
        assert cycle.started_by is None and cycle.current_reading is not None
        assert cycle.current_reading.id == reading.id
        assert recorded.opened_watering_id is not None  # the must-do watering for today
        await h.settle()
        advice = await engine.guarded_advice(monstera)
        assert advice.action is DecisionAction.water  # a fresh ready reading allows it
        assert [
            o.origin for o in await tasks.open_for_plant(monstera) if o.kind is TaskKind.water
        ] == [TaskOrigin.ready_reading]  # and opens a must-do watering for today
        assert len(await h.care_rows("monstera")) == 1  # the reading made no care entry

        # 5. the estimator's date follows the reported date: the same plant reported 3 and 14 days ago
        few, longer = await engine.estimate(twin), await engine.estimate(twin_b)
        assert few.ready_on is not None and longer.ready_on is not None
        assert few.interval_days == longer.interval_days and few.is_estimate and longer.is_estimate
        assert (few.ready_on - longer.ready_on).days == 11, (few.ready_on, longer.ready_on)
        week = await engine.estimate(monstera)  # and it is the reported day plus the interval
        assert week.ready_on is not None
        expected = (now - timedelta(days=7)).date() + timedelta(days=week.interval_days)
        assert abs((week.ready_on - expected).days) <= 1
        h.assert_private_only()
        print_traffic(h, "test_k_new_plants")
