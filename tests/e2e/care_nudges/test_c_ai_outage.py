"""Scenario C: the AI is unavailable during the 06:00 evaluation (T52a)."""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from typing import Any

from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import CareKind, DecisionAction, DecisionSource, PlantStatus
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import CareInput
from tests.e2e.care_nudges.helpers_1 import decisions_on, job_runs, print_traffic, script_species
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output
from tests.fakes.household import seed_cycles

DAY1, DAY2, DAY3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
PLANTS = ("monstera", "fern", "unknown_plant")


def mentions(nickname: str) -> Callable[[dict[str, Any]], bool]:
    return lambda body: nickname in json.dumps(body)


async def test_c_ai_outage_during_evaluation(
    e2e_factory: Callable[..., AbstractAsyncContextManager[Harness]],
) -> None:
    async with e2e_factory(load=False) as h:
        alex, anna = h.alex, h.anna
        script_species(h)
        water = ok(decision_output(action=DecisionAction.water, review_in_days=1))
        check = ok(decision_output(action=DecisionAction.check_first, review_in_days=1))
        h.ai.script("daily_decision", water, repeat=True, match=mentions("Monstera"))
        h.ai.script("daily_decision", check, repeat=True, match=mentions("Fern"))
        h.ai.script("daily_decision", check, repeat=True, match=mentions("Plant 9"))
        ids = await h.load_household(only=PLANTS)
        await seed_cycles(
            h.services, "monstera", 3, 7, h.clock.now() - timedelta(days=7), clock=h.clock
        )
        await h.advance_to(h.local(DAY1, 6, 0))
        day1 = [d for d in await decisions_on(h, DAY1) if d.superseded_at is None]
        assert {d.source for d in day1} == {DecisionSource.ai}
        await h.advance_to(h.local(DAY1, 21, 0))

        # day 2: the AI is down at 06:00
        h.ai.unavailable()
        calls_before = h.ai.calls("daily_decision")
        await h.advance_to(h.local(DAY2, 6, 30))
        runs = await job_runs(h, "engine.evaluate", DAY2)
        assert len(runs) == 1 and runs[0].outcome.value == "ok"  # an outage is not a failed run
        day2 = {d.plant_id: d for d in await decisions_on(h, DAY2) if d.superseded_at is None}
        assert sorted(day2) == sorted(ids[k] for k in PLANTS)  # every plant has its decision
        assert {d.source for d in day2.values()} == {DecisionSource.fallback}
        assert all(d.failure_kind is None for d in day2.values())
        engine = h.container.get(Engine)
        for key in PLANTS:
            plant = PlantId(ids[key])
            decision = day2[plant]
            advice = await engine.guarded_advice(plant)
            # the fallback passes the guards: no watering advice for a plant the guards hold back
            if decision.action is DecisionAction.water:
                assert key == "monstera"
                assert not any(h.kind == "water" for h in advice.holds)
            if key in ("fern", "unknown_plant"):
                assert decision.action is DecisionAction.check_first
                assert advice.action is DecisionAction.check_first
        assert h.ai.calls("daily_decision") > calls_before  # it was tried, never answered
        assert (
            await h.services.inventory.plant(PlantId(ids["fern"]))
        ).status is PlantStatus.stressed

        await h.advance_to(h.local(DAY2, 8, 30))
        messages = await h.care_messages(DAY2)
        assert len(messages) == 1
        for member in (alex, anna):
            text = "\n".join(p.text for p in await h.care_message_pages(member, DAY2))
            assert "Monstera</b> - water" in text or "Monstera</b> - check" in text
            assert "Fern</b>" in text  # the stressed fern's check is in its trouble section
        today = await alex.today()
        assert "Water · <b>Fern</b>" not in today and "Water · <b>Plant 9</b>" not in today

        # the AI is back: a change to a plant (Anna turns the monstera) queues its re-evaluation, which asks the AI
        # again and replaces the outage's fallback; the next morning's evaluation then needs no fallback at all
        h.ai.available()
        asked = h.ai.calls("daily_decision")
        anna_actor = await h.actor_of(anna)
        await h.services.care.log_care(
            anna_actor, PlantId(ids["monstera"]), CareInput(kind=CareKind.rotate)
        )
        await h.advance_to(h.local(DAY2, 9, 0))
        assert h.ai.calls("daily_decision") > asked
        current = {d.plant_id: d for d in await decisions_on(h, DAY2) if d.superseded_at is None}
        assert current[ids["monstera"]].source is DecisionSource.ai
        assert current[ids["fern"]].source is DecisionSource.fallback  # nothing changed for it

        await h.advance_to(h.local(DAY3, 6, 30))
        runs = await job_runs(h, "engine.evaluate", DAY3)
        assert len(runs) == 1 and runs[0].outcome.value == "ok"
        day3 = await decisions_on(h, DAY3)
        assert DecisionSource.fallback not in {d.source for d in day3}
        h.assert_private_only()
        print_traffic(h, "test_c_ai_outage_during_evaluation")
