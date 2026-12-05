"""Scenario S: growing media and guards (C1-C5)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from typing import Any

import pytest

from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    DecisionAction,
    NudgeKind,
    ReadingLevel,
    ReadingMeaning,
    StandingRiskKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    WateringMethod,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import OperationId
from plantnurse.domain.nudges import CareMessageContent
from plantnurse.domain.services import CompletionInput, ReadingInput
from tests.e2e.care_nudges.helpers_2 import (
    jump_to,
    nudges,
    open_items,
    pid,
    read,
    seed_healthy,
    show_traffic,
    timeline,
    update_settings,
    water,
    world,
)
from tests.e2e.harness import Harness
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import decision_output


def on_day(h: Harness, day: date) -> Callable[[dict[str, Any]], bool]:
    """A scripted answer that is only given while the clock stands on this household-local day."""
    return lambda _body: h.clock.now().astimezone(h.local(0).tzinfo).date() == day


Factory = Callable[..., AbstractAsyncContextManager[Harness]]
DAY1, DAY2, DAY3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
WET_HISTORY = [  # two cycles of 14 days, each with the wet reading on day 13, and a third still running
    (42.0, "water", None),
    (29.0, "read", ReadingLevel.wet),
    (28.0, "water", None),
    (15.0, "read", ReadingLevel.wet),
    (14.0, "water", None),
    (0.5, "read", ReadingLevel.wet),
]


async def risk_kinds(h: Harness, key: str) -> set[StandingRiskKind]:
    advisor = h.container.get(CareAdvisor)
    return {r.kind for r in await advisor.evaluate_risks(pid(h, key)) if r.closed_at is None}


async def test_reservoir_and_water_culture_plants_keep_their_own_rules(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["pothos_reservoir", "tradescantia_water", "monstera"]) as h:
        advisor, engine = h.container.get(CareAdvisor), h.container.get(Engine)
        pothos, tradescantia = pid(h, "pothos_reservoir"), pid(h, "tradescantia_water")
        # the check by medium: a reservoir for clay pebbles, nothing for water culture
        wording = await advisor.check_wording(pothos)
        assert wording is not None and wording.check_kind is CheckKind.reservoir
        assert [a.meaning for a in wording.answers] == [
            ReadingMeaning.ready,
            ReadingMeaning.ready,
            ReadingMeaning.veto,
        ]
        assert await advisor.check_wording(tradescantia) is None
        assert (await advisor.technique_for(pothos)).method is WateringMethod.reservoir_refill
        assert (await advisor.technique_for(tradescantia)).method is WateringMethod.water_change
        for key, kind in (
            ("tradescantia_water", CheckKind.finger_depth),
            ("pothos_reservoir", CheckKind.finger_depth),
        ):
            with pytest.raises(ValidationFailed):  # the check kind must belong to the medium
                await h.services.care.record_reading(
                    await h.actor_of(h.alex),
                    pid(h, key),
                    ReadingInput(check_kind=kind, level=ReadingLevel.dry),
                )
        assert (
            await h.care_rows("tradescantia_water") == []
        )  # a refused reading leaves nothing behind

        # tasks: water changes for the water-culture plant, never a check; refills for the reservoir plant
        await seed_healthy(h, "pothos_reservoir")
        await h.advance_by(timedelta(hours=2))
        kinds = {o.kind for o in await open_items(h, "tradescantia_water")}
        assert TaskKind.water_change in kinds
        assert not kinds & {
            TaskKind.check,
            TaskKind.reservoir_check,
            TaskKind.water,
            TaskKind.refill,
        }
        assert not await h.services.care.readings(tradescantia)

        # a low reservoir opens a must-do refill (never a "watering")
        low = await read(h, h.anna, "pothos_reservoir", CheckKind.reservoir, ReadingLevel.low)
        assert low.reading.meaning is ReadingMeaning.ready and low.opened_watering_id is not None
        opened = await h.services.tasks.get(low.opened_watering_id)
        assert opened.kind is TaskKind.refill and opened.origin is TaskOrigin.ready_reading
        assert opened.earliest_on == opened.latest_on == DAY1
        # a "fine" reservoir blocks the refill for a day, and is never "too wet"
        fine = await read(h, h.alex, "pothos_reservoir", CheckKind.reservoir, ReadingLevel.fine)
        assert fine.reading.meaning is ReadingMeaning.veto
        advice = await engine.guarded_advice(pothos)
        assert advice.action is not DecisionAction.water
        why = " ".join(
            [hold.reason for hold in advice.holds]
            + [e.summary for hold in advice.holds for e in hold.evidence]
        )
        assert "reservoir was reported fine" in why.lower(), why
        assert "wet" not in why.lower()

        # "fine" at the due day in two cycles never opens the chronically-wet risk; wet soil does
        await timeline(
            h,
            "pothos_reservoir",
            CareKind.refill,
            CheckKind.reservoir,
            [(e[0] + 60, e[1], ReadingLevel.fine if e[2] else None) for e in WET_HISTORY],
        )
        assert StandingRiskKind.chronically_wet not in await risk_kinds(h, "pothos_reservoir")
        await timeline(h, "monstera", CareKind.water, CheckKind.finger_depth, WET_HISTORY)
        assert StandingRiskKind.chronically_wet in await risk_kinds(h, "monstera")  # the control
        await show_traffic(h, "s_media")


async def test_check_wording_and_windows_by_class(e2e_factory: Factory) -> None:
    async with world(e2e_factory, ["orchid", "fern", "sansevieria", "calathea"]) as h:
        advisor, engine = h.container.get(CareAdvisor), h.container.get(Engine)
        orchid, fern, sansevieria, calathea = (
            pid(h, k) for k in ("orchid", "fern", "sansevieria", "calathea")
        )
        # the orchid: pot weight and root colour, and its watering is a soak
        wording = await advisor.check_wording(orchid)
        assert wording is not None and wording.check_kind is CheckKind.bark_weight
        assert "weight" in wording.short.lower() and "roots" in wording.short.lower()
        assert "heavy" in wording.question and "roots" in wording.question
        technique = await advisor.technique_for(orchid)
        assert technique.method is WateringMethod.bark_soak and technique.text.startswith("Soak")
        # the fern: top 2 cm; the sansevieria: the whole pot
        wording = await advisor.check_wording(fern)
        assert wording is not None and wording.check_kind is CheckKind.top_2cm
        assert wording.short == "Top 2 cm" and wording.answers[0].label == "Dry"
        wording = await advisor.check_wording(sansevieria)
        assert wording is not None and wording.check_kind is CheckKind.whole_pot
        assert wording.short == "Whole pot" and wording.answers[0].label == "Dry through"

        # the fern is watered when its top 2 cm is dry, and only then (a stressed plant: check first)
        assert (await engine.guarded_advice(fern)).action is DecisionAction.check_first
        moist = await read(h, h.alex, "fern", CheckKind.top_2cm, ReadingLevel.still_moist)
        assert (
            moist.reading.meaning is ReadingMeaning.not_ready and moist.opened_watering_id is None
        )
        assert (await engine.guarded_advice(fern)).action is not DecisionAction.water
        dry = await read(h, h.anna, "fern", CheckKind.top_2cm, ReadingLevel.dry)
        assert dry.reading.meaning is ReadingMeaning.ready and dry.opened_watering_id is not None
        assert (await engine.guarded_advice(fern)).action is DecisionAction.water
        # a stressed plant's watering has a zero-width window; its rotation keeps +-7 days
        due = DAY3
        window = await engine.window_for(TaskKind.water, TaskOrigin.decision, fern, due)
        assert window.earliest_on == window.latest_on == due
        window = await engine.window_for(TaskKind.check, TaskOrigin.decision, fern, due)
        assert window.earliest_on == window.latest_on == due
        window = await engine.window_for(TaskKind.rotate, TaskOrigin.recurrence, fern, due)
        assert (window.earliest_on, window.latest_on) == (
            due - timedelta(days=7),
            due + timedelta(days=7),
        )
        window = await engine.window_for(TaskKind.water, TaskOrigin.decision, sansevieria, due)
        assert window.earliest_on == due  # drought-tolerant: never early

        # C4, the critical calathea: ready at 12:30, then a watering entered at 21:00 dated 08:00
        await jump_to(h, h.local(DAY1, 12, 30))
        ready = await read(h, h.alex, "calathea", CheckKind.top_2cm, ReadingLevel.dry)
        assert ready.opened_watering_id is not None
        assert (await engine.guarded_advice(calathea)).action is DecisionAction.water
        await jump_to(h, h.local(DAY1, 21, 0))
        await water(h, h.alex, "calathea", happened_at=h.local(DAY1, 8, 0))
        cycle = await h.services.care.care_cycle(calathea)
        assert cycle.started_by is not None and cycle.current_reading is None
        assert [r.id for r in cycle.readings] == []
        assert len(await h.services.care.readings(calathea)) == 1  # the record is kept
        advice = await engine.guarded_advice(calathea)
        assert advice.action is DecisionAction.check_first, (
            "watering is not advised without a current reading"
        )
        await show_traffic(h, "s_classes")


async def test_a_healthy_average_plant_answered_still_moist_is_not_advised_to_water(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera"]) as h:
        engine = h.container.get(Engine)
        monstera = pid(h, "monstera")
        await seed_healthy(h, "monstera")
        await h.advance_by(timedelta(minutes=45))
        before = [o for o in await open_items(h, "monstera", TaskKind.water)]
        assert len(before) == 1 and before[0].due_on == DAY1
        assert (
            await engine.guarded_advice(monstera)
        ).action is DecisionAction.water  # healthy: no reading needed
        with pytest.raises(
            ValidationFailed
        ):  # "still moist" is the top-2-cm word, not the finger-depth one
            await h.services.care.record_reading(
                await h.actor_of(h.anna),
                monstera,
                ReadingInput(check_kind=CheckKind.finger_depth, level=ReadingLevel.still_moist),
            )
        # Anna answers the watering task with "Not yet: moist" (the reading response)
        revision = (await h.services.inventory.plant(monstera)).care_state_revision
        done = await h.services.tasks.complete(
            await h.actor_of(h.anna),
            before[0].id,
            revision,
            CompletionInput(
                response=TaskResponse.reading,
                check_kind=CheckKind.finger_depth,
                level=ReadingLevel.moist,
            ),
            operation_id=OperationId("e2e2:moist"),
        )
        assert done.outcome == "completed" and (done.record_ref or "").startswith("reading:")
        await h.settle()
        assert (await engine.guarded_advice(monstera)).action is not DecisionAction.water
        after = await open_items(h, "monstera", TaskKind.water)
        assert [o.id for o in after] == [before[0].id], "the same occurrence, never a second one"
        assert after[0].state.value == "open" and after[0].due_on > before[0].due_on, "re-dated"
        redated = after[0].due_on
        await h.advance_by(timedelta(minutes=35))  # the re-evaluation sees the not-ready reading
        assert not [
            o for o in await open_items(h, "monstera", TaskKind.water) if o.id != before[0].id
        ]
        assert redated > DAY1
        wet = await read(h, h.alex, "monstera", CheckKind.finger_depth, ReadingLevel.wet)
        assert wet.reading.meaning is ReadingMeaning.veto
        stored = await h.services.care.readings(monstera, since=h.clock.now() - timedelta(hours=2))
        by_level = {r.level: r.meaning for r in stored}
        assert by_level == {
            ReadingLevel.moist: ReadingMeaning.not_ready,
            ReadingLevel.wet: ReadingMeaning.veto,
        }
        await show_traffic(h, "s_moist")


async def test_a_preferred_care_day_never_pulls_a_drought_tolerant_watering_early(
    e2e_factory: Factory,
) -> None:
    async with world(e2e_factory, ["monstera", "sansevieria"]) as h:
        await seed_healthy(h, "monstera", last_days_ago=5)  # due Thu 3 Dec, window from Wed 2 Dec
        await seed_healthy(
            h, "sansevieria", interval=14, last_days_ago=12
        )  # due Thu 3 Dec, never early
        await update_settings(h, preferred_care_days=(3,))  # Wednesday
        # the advisor says: water on Thu 3 Dec, whichever day it is asked
        h.ai.available()
        for today, due_in in ((DAY1, 2), (DAY2, 1)):
            h.ai.script(
                "daily_decision",
                ok(
                    decision_output(
                        action=DecisionAction.water, due_in_days=due_in, review_in_days=1
                    )
                ),
                repeat=True,
                match=on_day(h, today),
            )
        await h.advance_by(timedelta(hours=1))  # the re-evaluations the seeded waterings queued
        await jump_to(h, h.local(DAY2, 5, 59))
        await h.advance_to(h.local(DAY2, 8, 5))
        waters = {
            k: [o for o in await open_items(h, k, TaskKind.water)]
            for k in ("monstera", "sansevieria")
        }
        assert len(waters["monstera"]) == 1
        assert waters["monstera"][0].earliest_on == DAY2 and waters["monstera"][0].due_on == DAY3
        assert waters["sansevieria"], "the drought-tolerant plant has a watering planned"
        for o in waters["sansevieria"]:  # drought-tolerant: never early
            assert o.earliest_on == o.due_on and o.due_on >= DAY3
        upcoming = await h.container.get(Engine).upcoming(DAY2, 3)
        wednesday = next(d for d in upcoming.days if d.day == DAY2)
        assert wednesday.is_care_day and waters["monstera"][0].id in wednesday.occurrence_ids
        assert not {o.id for o in waters["sansevieria"]} & set(wednesday.occurrence_ids)
        (message,) = await nudges(h, NudgeKind.care_message, DAY2)
        content = message.content
        assert isinstance(content, CareMessageContent)
        held = {i.occurrence_id for g in (*content.trouble, *content.rooms) for i in g.items}
        assert waters["monstera"][0].id in held
        assert not {o.id for o in waters["sansevieria"]} & held
        await show_traffic(h, "s_preferred")
