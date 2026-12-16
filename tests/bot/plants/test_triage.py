"""Triage, the diagnosis card, the rescue plan and the second opinion (brief steps 5 and 10)."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

import pytest
from aiogram.methods import SendChatAction, SendMessage

from plantnurse.bot.plants.callbacks import RescueCb
from plantnurse.bot.plants.common import FlowStore
from plantnurse.bot.plants.constants import HELD_FEED
from plantnurse.bot.plants.triage import split_text
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.bot.ui.constants import WORKING_ACTION_INTERVAL_S, WORKING_LINE
from plantnurse.bot.ui.text import rendered_length
from plantnurse.bot.ui.theme import ACTION_WORD, STATUS_MARK, STATUS_WORD
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import DiagnoseOutput
from plantnurse.domain.bot_framework import CheckSoilParams, TriageParams
from plantnurse.domain.care_advisor import PlanStepView, PlanView
from plantnurse.domain.enums import (
    DecisionAction,
    DiagnosisAction,
    FeedAdvice,
    Language,
    PhotoSource,
    PlanKind,
    PlantStatus,
    SymptomKind,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import (
    DiagnosisActionItem,
    NewOccurrence,
)
from tests.bot.plants.conftest import ADMIN, HELPER, Harness, flow_state, go, press
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import (
    diagnose_output,
    diagnosis_content,
    second_opinion_output,
    staged_plan,
)
from tests.fakes.telegram import RecordedMessage


async def open_triage(h: Harness, key: str, user: int = ADMIN) -> PlantId:
    plant = PlantId(h.ids[key])
    h.session.text(user, "/start")
    await h.pump()
    await press(h, user, pack_screen("pt", TriageParams(plant_id=plant)))
    return plant


def cards(h: Harness, user: int = ADMIN) -> list[RecordedMessage]:
    return [m for m in h.session.messages(user) if m.from_bot and "· diagnosis" in m.text]


async def run_to_diagnosis(h: Harness, key: str, *symptoms: str) -> PlantId:
    plant = await open_triage(h, key)
    for label in symptoms:
        await h.tap_and_pump(ADMIN, label)
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Wet")  # a wet reading: watering is not advised
    await h.tap_and_pump(ADMIN, "Diagnose now")
    return plant


async def test_the_severity_list_puts_the_most_urgent_first(plants_harness: Harness) -> None:
    h = plants_harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    await h.tap_and_pump(ADMIN, "Triage")
    labels = [b.text for b in h.buttons(ADMIN)]
    assert labels[0].startswith("🔴") and "Calathea" in labels[0]
    assert any(label.startswith("🟡") for label in labels[1:3])


async def test_symptoms_toggle_and_a_reading_comes_before_the_diagnosis(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    plant = await open_triage(h, "monstera")
    await h.tap_and_pump(ADMIN, "Yellowing")
    assert "✅ Yellowing" in [b.text for b in h.buttons(ADMIN)]
    await h.tap_and_pump(ADMIN, "Drooping")
    await h.tap_and_pump(ADMIN, "Yellowing")  # off again
    await h.tap_and_pump(ADMIN, "Next")
    assert "soil" in h.screen(ADMIN).text.lower()
    await h.tap_and_pump(ADMIN, "Moist")
    readings = await h.world.services.care.readings(plant)
    assert len(readings) == 1
    assert await h.world.services.care.entries(plant) == ()  # a reading, nothing else
    await h.tap_and_pump(ADMIN, "Diagnose now")
    kinds = [s.kind for s in await h.world.services.health.open_symptoms(plant)]
    assert kinds == [SymptomKind.drooping]


async def test_the_diagnosis_is_its_own_message_recorded_in_the_message_map(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    plant = await run_to_diagnosis(h, "monstera", "Yellowing")
    (card,) = cards(h)
    sent = [c for c in h.calls_of(SendMessage) if "· diagnosis" in (c.text or "")]
    assert len(sent) == 1  # a new message, not an edit of the screen
    assert await h.world.services.message_map.lookup(ADMIN, card.message_id) == plant
    assert "Check again on" in card.text
    assert [b.text for row in card.rows for b in row] == ["Cancel the follow-up"]
    assert h.screen(ADMIN).message_id > card.message_id  # the live screen goes below it


def watering_output() -> DiagnoseOutput:
    content = diagnosis_content().model_copy(
        update={
            "actions": (
                DiagnosisActionItem(action=DiagnosisAction.water, wording="Give it a good soak."),
            )
        }
    )
    return diagnose_output().model_copy(update={"content": content})


async def test_the_card_says_check_the_soil_first_instead_of_the_models_watering(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = await open_triage(h, "monstera")
    h.ai.arrange.script("diagnose", ok(watering_output()))
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Cannot check now")  # no reading: the engine says check first
    await h.tap_and_pump(ADMIN, "Diagnose now")
    advice = await h.world.engine.guarded_advice(plant)
    assert advice.action is DecisionAction.check_first
    (card,) = cards(h)
    assert "Check the soil first" in card.text
    assert "Give it a good soak." not in card.text


async def test_a_wet_reading_turns_the_models_watering_into_the_engines_line(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(watering_output()))
    plant = await run_to_diagnosis(h, "monstera")
    advice = await h.world.engine.guarded_advice(plant)
    assert advice.action is not DecisionAction.water
    (card,) = cards(h)
    assert ACTION_WORD[advice.action] in card.text
    assert "Give it a good soak." not in card.text


async def test_the_card_holds_feeding_the_engine_holds(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["calathea"])  # critical: the engine holds feeding
    content = diagnosis_content().model_copy(
        update={
            "actions": (
                DiagnosisActionItem(action=DiagnosisAction.feed, wording="Feed it a full dose."),
            )
        }
    )
    h.ai.arrange.script("diagnose", ok(diagnose_output().model_copy(update={"content": content})))
    await run_to_diagnosis(h, "calathea")
    assert (await h.world.engine.guarded_advice(plant)).feed is FeedAdvice.held
    (card,) = cards(h)
    assert HELD_FEED in card.text and "full dose" not in card.text


@pytest.mark.parametrize(
    ("key", "status"),
    [
        ("monstera", PlantStatus.healthy),
        ("fern", PlantStatus.stressed),
        ("aloe", PlantStatus.critical),
    ],
)
async def test_each_suggested_status_is_shown_as_a_suggestion(
    plants_harness: Harness, key: str, status: PlantStatus
) -> None:
    h = plants_harness
    content = diagnosis_content().model_copy(update={"suggested_status": status})
    h.ai.arrange.script("diagnose", ok(diagnose_output().model_copy(update={"content": content})))
    await run_to_diagnosis(h, key)
    (card,) = cards(h)
    assert card.text.startswith(STATUS_MARK[status])
    assert f"Status: {STATUS_WORD[status]} (suggested; a person confirms)" in card.text


async def hold_diagnosis(h: Harness) -> asyncio.Event:
    gate = asyncio.Event()
    real = h.ai.intelligence.diagnose

    async def slow(*args: Any, **kwargs: Any) -> Any:
        await gate.wait()
        return await real(*args, **kwargs)

    h.ai.intelligence.diagnose = slow  # type: ignore[method-assign]
    return gate


async def test_a_slow_diagnosis_shows_the_working_line_and_repeats_the_chat_action(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    gate = await hold_diagnosis(h)
    await open_triage(h, "monstera")
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Wet")
    h.clock.advance(timedelta(seconds=2))  # past the callback throttle
    h.tap(ADMIN, "Diagnose now")
    for _ in range(40):
        await asyncio.sleep(0.02)
    for _ in range(2):  # past the per-chat edit spacing, twice: the screen, then the working line
        h.clock.advance(timedelta(seconds=2))
        await asyncio.sleep(0.1)
    assert WORKING_LINE in h.screen(ADMIN).text
    first = len(h.calls_of(SendChatAction))
    assert first >= 1
    for _ in range(2):
        h.clock.advance(timedelta(seconds=WORKING_ACTION_INTERVAL_S))
        await asyncio.sleep(0.05)
    assert len(h.calls_of(SendChatAction)) > first
    gate.set()
    await go(h)
    assert len(cards(h)) == 1
    assert WORKING_LINE not in h.screen(ADMIN).text


async def test_cancel_while_the_diagnosis_runs_leaves_no_flow_behind(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    gate = await hold_diagnosis(h)
    await open_triage(h, "monstera")
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Wet")
    h.clock.advance(timedelta(seconds=2))  # past the callback throttle
    h.tap(ADMIN, "Diagnose now")
    for _ in range(40):
        await asyncio.sleep(0.02)
    h.clock.advance(timedelta(seconds=2))
    await asyncio.sleep(0.1)
    h.clock.advance(timedelta(seconds=2))
    h.tap(ADMIN, "Cancel")
    await asyncio.sleep(0.1)
    gate.set()
    await go(h)
    assert await flow_state(h) is None
    assert "tri" not in await FlowStore(h.app.container).data(ADMIN)
    assert len(cards(h)) == 1  # the card is still sent, as its own message
    assert "Triage" not in h.screen(ADMIN).text  # the screen was not redrawn as a triage screen


async def test_cancel_follow_up_resolves_the_occurrence_and_the_card_says_so(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    plant = PlantId(h.ids["monstera"])
    # the engine creates the follow-up from the diagnosis event; the fake engine does not run here
    due = h.clock.now().date() + timedelta(days=7)
    await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.follow_up,
            origin=TaskOrigin.diagnosis_follow_up,
            due_on=due,
            earliest_on=due,
            latest_on=due,
            idempotency_key="engine:follow_up:1",
            source_ref="diagnosis:1",
        ),
    )
    await run_to_diagnosis(h, "monstera")
    (card,) = cards(h)
    h.session.callback(ADMIN, card.message_id, card.rows[0][0].callback_data or "")
    await go(h)
    assert not [
        o
        for o in await h.world.services.tasks.open_for_plant(plant)
        if o.kind is TaskKind.follow_up
    ]
    (card,) = cards(h)
    assert "cancelled" in card.text and not card.rows


async def test_rescue_plan_is_offered_only_for_a_critical_result(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await run_to_diagnosis(h, "monstera")
    assert all("Rescue plan" not in b.text for row in cards(h)[0].rows for b in row)

    critical = diagnosis_content().model_copy(update={"suggested_status": PlantStatus.critical})
    h.ai.arrange.script("diagnose", ok(diagnose_output().model_copy(update={"content": critical})))
    plant = await run_to_diagnosis(h, "fern")
    card = cards(h)[-1]
    labels = [b.text for row in card.rows for b in row]
    assert "🛟 Rescue plan" in labels
    rescue = next(b for row in card.rows for b in row if "Rescue" in b.text)
    h.session.callback(ADMIN, card.message_id, rescue.callback_data or "")
    await go(h)
    assert "being prepared" in h.screen(ADMIN).text
    await h.world.services.health.record_plan(SYSTEM, plant, PlanKind.rescue, staged_plan())
    h.session.callback(ADMIN, card.message_id, rescue.callback_data or "")
    await go(h)
    # a recorded plan is only ever shown through the advisor's guarded view; the fake has none yet
    assert "being prepared" in h.screen(ADMIN).text
    h.world.advisor.current_plan = plan_of(  # type: ignore[method-assign]
        plant, step(0, DiagnosisAction.withhold_water, "Let the soil dry out.")
    )
    h.session.callback(ADMIN, card.message_id, rescue.callback_data or "")
    await go(h)
    plan = h.screen(ADMIN)
    assert "rescue plan" in plan.text and "Let the soil dry out." in plan.text
    assert await h.world.services.message_map.lookup(ADMIN, plan.message_id) == plant


def step(day: int, action: DiagnosisAction, wording: str, reason: str | None = None) -> Any:
    return PlanStepView(
        day_offset=day,
        due_on=date(2026, 12, 1) + timedelta(days=day),
        action=action,
        wording=wording,
        observation=None,
        held=reason is not None or wording in HELD_WORDS,
        held_reason=reason,
        occurrence_id=None,
    )


HELD_WORDS = ("Check the soil first", "No feeding for now")


def plan_of(plant: PlantId, *steps: Any, kind: PlanKind = PlanKind.rescue) -> Any:
    async def current_plan(plant_id: PlantId, *, lang: Language = Language.en) -> PlanView:
        return PlanView(
            plant_id=plant,
            plan_kind=kind,
            health_log_id=None,
            diagnosis_id=None,
            starts_on=date(2026, 12, 1),
            steps=tuple(steps),
            standing_instructions="Keep it bright.",
        )

    return current_plan


async def open_rescue_plan(h: Harness) -> RecordedMessage:
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    plant = PlantId(h.ids["fern"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, RescueCb(plant_id=plant).pack())
    return h.screen(ADMIN)


async def test_a_held_repot_step_shows_its_reason_and_is_not_an_instruction(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["fern"])
    h.world.advisor.current_plan = plan_of(  # type: ignore[method-assign]
        plant,
        step(0, DiagnosisAction.repot, "Repot into fresh mix today.", "Repotting adds stress."),
        step(3, DiagnosisAction.observe, "Check the new leaves."),
    )
    text = (await open_rescue_plan(h)).text
    assert "On hold (repot): Repotting adds stress." in text
    assert "Repot into fresh mix today" not in text
    assert "Check the new leaves." in text and "Keep it bright." in text


async def test_a_water_step_the_guards_block_is_not_shown_as_water_now(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["fern"])
    h.world.advisor.current_plan = plan_of(  # type: ignore[method-assign]
        plant, step(0, DiagnosisAction.water, "Check the soil first")
    )
    text = (await open_rescue_plan(h)).text
    assert "On hold (water): Check the soil first" in text
    assert "Water now" not in text and "Water thoroughly" not in text


async def test_no_guarded_plan_keeps_the_being_prepared_line(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["fern"])
    # a raw rescue plan on record must not be printed when the advisor has no view of it
    await h.world.services.health.record_plan(SYSTEM, plant, PlanKind.rescue, staged_plan())
    text = (await open_rescue_plan(h)).text
    assert "being prepared" in text and "Let the soil dry out." not in text


async def test_a_second_opinion_plan_is_shown_through_the_same_guarded_view(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.world.advisor.current_plan = plan_of(  # type: ignore[method-assign]
        plant,
        step(0, DiagnosisAction.repot, "Repot at once.", "Keep it in one place for two weeks."),
        kind=PlanKind.second_opinion,
    )
    revised = second_opinion_output(holds=False)
    opinion = revised.opinion.model_copy(update={"revised_plan": staged_plan()})
    h.ai.arrange.script("rescue_plan", ok(revised.model_copy(update={"opinion": opinion})))
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    await h.tap_and_pump(ADMIN, "Not now")  # the first open asks a fact
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    await h.tap_and_pump(ADMIN, "Second opinion")
    text = next(m for m in h.session.messages(ADMIN) if "second opinion" in m.text).text
    assert "Revised plan" in text
    assert "On hold (repot): Keep it in one place for two weeks." in text
    assert "Repot at once" not in text and "Let the soil dry out." not in text


async def test_an_extra_photo_is_attached_to_the_diagnosis(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    plant = await open_triage(h, "monstera")
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Moist")
    h.session.photo(ADMIN)
    await go(h)
    assert "1 attached" in h.screen(ADMIN).text
    await h.tap_and_pump(ADMIN, "Diagnose now")
    (att,) = await h.world.services.photos.attachments(plant, limit=10)
    assert att.source is PhotoSource.diagnosis


async def test_when_diagnosis_is_unavailable_triage_says_so_and_offers_the_soil_check(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.unavailable()
    await run_to_diagnosis(h, "monstera", "Yellowing")
    assert not cards(h)
    assert "could not diagnose" in h.screen(ADMIN).text
    labels = [b.text for b in h.buttons(ADMIN)]
    assert "🔁 Try again" in labels and any("Check soil" in label for label in labels)
    h.ai.arrange.unavailable(False)
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await h.tap_and_pump(ADMIN, "Try again")
    assert len(cards(h)) == 1


async def test_a_photo_after_a_finished_triage_starts_add_plant(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("diagnose", ok(diagnose_output()))
    await run_to_diagnosis(h, "monstera")
    h.ai.arrange.unavailable()
    h.session.photo(ADMIN)
    await go(h)
    assert "Add a plant" in h.screen(ADMIN).text


async def test_long_cards_split_by_rendered_length_without_cutting() -> None:
    blocks = [("word " * 300).strip() for _ in range(6)] + ["tail"]
    parts = split_text(blocks)
    assert len(parts) > 1 and all(rendered_length(p) <= 4096 for p in parts)
    assert " ".join(" ".join(parts).split()) == " ".join(" ".join(blocks).split())


async def test_second_opinion_is_admin_only_and_its_own_recorded_message(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(HELPER, "/start")
    await h.pump()
    await press(h, HELPER, f"cgo:cc:{int(plant)}")
    assert "Second opinion" not in [b.text for b in h.buttons(HELPER)]
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h, ADMIN, f"cgo:cc:{int(plant)}"
    )  # the helper's open asked nothing: the admin is asked
    await h.tap_and_pump(ADMIN, "Not now")
    await press(h, ADMIN, f"cgo:cc:{int(plant)}")
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=False)))
    await h.tap_and_pump(ADMIN, "Second opinion")
    sent = [c for c in h.calls_of(SendMessage) if "second opinion" in (c.text or "")]
    assert len(sent) == 1
    opinion = next(m for m in h.session.messages(ADMIN) if "second opinion" in m.text)
    assert "may not be right" in opinion.text and "Wet roots" in opinion.text
    assert await h.world.services.message_map.lookup(ADMIN, opinion.message_id) == plant


async def test_starting_triage_keeps_other_plants_undo_markers(plants_harness: Harness) -> None:
    h = plants_harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    monstera = PlantId(h.ids["monstera"])
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=monstera)))
    await h.tap_and_pump(ADMIN, "Moist")
    assert "↩ Undo reading" in [b.text for b in h.buttons(ADMIN)]
    await press(h, ADMIN, pack_screen("pt", TriageParams(plant_id=PlantId(h.ids["fern"]))))
    await h.tap_and_pump(ADMIN, "Yellowing")  # the triage flow starts for the fern
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=monstera)))
    assert "↩ Undo reading" in [b.text for b in h.buttons(ADMIN)]
