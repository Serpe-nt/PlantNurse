"""QA round 7: Yesterday across DST, symptom-gone wording, species length, withdrawn questions, stale fact codes,
the photo count, bark advice wording, reading operation IDs, rescue-plan day labels, busy triage, two albums."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from plantnurse.bot.plants.callbacks import ReadCb
from plantnurse.bot.plants.common import FlowStore, advice_lines, when_to_time
from plantnurse.bot.plants.constants import NAME_MAX
from plantnurse.bot.plants.triage import action_line, plan_view_blocks
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.bot.ui.constants import ERROR_LINE, STALE_BUTTON_LINE
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import DiagnosisRequest
from plantnurse.domain.bot_framework import (
    CheckSoilParams,
    IntakeQuestionParams,
    PagedPlantParams,
    PlantParams,
    TriageParams,
)
from plantnurse.domain.care_advisor import PlanStepView, PlanView
from plantnurse.domain.enums import (
    DecisionAction,
    DiagnosisAction,
    FactState,
    FeedAdvice,
    GrowingMedium,
    Language,
    LazyFact,
    PhotoSource,
    PlanKind,
    SymptomKind,
    TaskKind,
    TaskOrigin,
)
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import NewOccurrence
from tests.bot.plants.conftest import ADMIN, Harness, flow_state, go, press, say
from tests.bot.plants.test_triage import cards, watering_output
from tests.bot.snapshots.test_ukrainian import members_in_ukrainian
from tests.fakes.claude_client import ok
from tests.fakes.telegram import _jpeg

BERLIN = ZoneInfo("Europe/Berlin")


def test_yesterday_after_the_spring_clock_change_is_the_previous_local_day() -> None:
    now = datetime(2026, 3, 30, 0, 30, tzinfo=BERLIN).astimezone(UTC)
    got = when_to_time("yesterday", now, "Europe/Berlin")
    assert got is not None
    assert got.astimezone(BERLIN) == datetime(2026, 3, 29, 0, 30, tzinfo=BERLIN)


def test_yesterday_keeps_the_wall_clock_on_an_ordinary_day() -> None:
    now = datetime(2026, 12, 10, 14, 5, tzinfo=BERLIN).astimezone(UTC)
    got = when_to_time("yesterday", now, "Europe/Berlin")
    assert got is not None and got.astimezone(BERLIN) == datetime(2026, 12, 9, 14, 5, tzinfo=BERLIN)


async def _clamp_closing_to_the_sighting(h: Harness) -> None:
    """The real service moves a closed_at before the sighting up to it (services.md Health rule 2)."""
    health = h.world.services.health
    close = health.close_symptom

    async def clamped(
        actor: Actor, symptom_id: Any, *, closed_at: datetime | None = None, **kw: Any
    ) -> Any:
        seen = next(
            s for s in await health.symptoms(PlantId(h.ids["monstera"])) if s.id == symptom_id
        )
        if closed_at is not None:
            closed_at = max(closed_at, seen.observed_at)
        return await close(actor, symptom_id, closed_at=closed_at, **kw)

    health.close_symptom = clamped  # type: ignore[method-assign]


async def test_symptom_gone_yesterday_is_confirmed_as_the_time_that_was_recorded(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    await _clamp_closing_to_the_sighting(h)
    await h.world.services.health.record_symptom(
        await h.world.admin(), plant, SymptomKind.yellowing
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pl", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Yellowing is gone")
    await h.tap_and_pump(ADMIN, "Yesterday")
    text = h.screen(ADMIN).text
    (symptom,) = await h.world.services.health.symptoms(plant, include_closed=True)
    assert symptom.closed_at == symptom.observed_at  # recorded as seen just now
    assert "symptom gone, earlier today" in text and "yesterday" not in text


async def test_a_species_name_longer_than_the_intake_limit_is_refused_on_edit(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    before = (await h.world.services.inventory.plant(plant)).species_name
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pe", PlantParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Species")
    await say(h, ADMIN, "🌿" * (NAME_MAX + 1))
    assert "Please use a shorter name." in h.screen(ADMIN).text
    assert (await h.world.services.inventory.plant(plant)).species_name == before
    await say(h, ADMIN, "N" * NAME_MAX)  # the limit itself is fine
    assert (await h.world.services.inventory.plant(plant)).species_name == "N" * NAME_MAX


async def _question_for(h: Harness, key: str, fact: LazyFact) -> Any:
    plant = PlantId(h.ids[key])
    today = h.clock.now().date()
    occ = await h.world.services.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=TaskKind.intake_question,
            origin=TaskOrigin.intake_question,
            due_on=today,
            earliest_on=today,
            latest_on=today,
            idempotency_key=f"test:q7:{key}:{fact.value}",
            payload={"fact": fact.value},
        ),
    )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(
        h,
        ADMIN,
        pack_screen("pq", IntakeQuestionParams(plant_id=plant, fact=fact, occurrence_id=occ.id)),
    )
    return occ


async def test_a_withdrawn_question_still_keeps_the_answer_given(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    occ = await _question_for(h, "aloe", LazyFact.new_to_home)
    await h.world.services.tasks.supersede(
        SYSTEM, occ.id
    )  # the lapse withdrew it, the screen is open
    await h.tap_and_pump(ADMIN, "Yes, it is new")
    states = await h.world.services.inventory.fact_states(plant)
    assert states.get(LazyFact.new_to_home) is FactState.answered
    assert (await h.world.services.inventory.plant(plant)).new_to_home_on == h.clock.now().date()
    assert "already answered" not in h.screen(ADMIN).text


async def test_a_question_really_answered_elsewhere_is_still_already_answered(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["aloe"])
    occ = await _question_for(h, "aloe", LazyFact.new_to_home)
    admin = await h.world.admin()
    from plantnurse.domain.services import PlantFactsUpdate

    await h.world.services.inventory.update_facts(
        admin, plant, PlantFactsUpdate(new_to_home_on=None), occurrence_id=occ.id
    )
    await h.tap_and_pump(ADMIN, "Yes, it is new")
    assert "already answered" in h.screen(ADMIN).text
    assert (
        await h.world.services.inventory.plant(plant)
    ).new_to_home_on is None  # their answer stays


@pytest.mark.parametrize("data", ["piq:1:zz:x:0", "pio:1:zz:x:0:0", "piq:999999:xx:yy:0"])
async def test_an_intake_button_with_an_unknown_fact_code_is_a_stale_button(
    plants_harness: Harness, data: str
) -> None:
    h = plants_harness
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, data)
    text = h.screen(ADMIN).text
    assert ERROR_LINE not in text and STALE_BUTTON_LINE in text


async def test_the_photo_screen_counts_every_photo_of_the_plant(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    admin = await h.world.admin()
    for i in range(52):
        await h.world.services.photos.add(
            admin, plant, _jpeg(gps=False), source=PhotoSource.timeline, operation_id=f"q7-{i}"
        )
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pp", PagedPlantParams(plant_id=plant)))
    assert "photo 1 of 52" in h.screen(ADMIN).text


def _advice() -> Any:
    return SimpleNamespace(
        action=DecisionAction.check_first,
        next_on=None,
        holds=(),
        alerts=(),
        technique=None,
    )


def test_advice_lines_name_the_bark_when_the_medium_is_bark() -> None:
    soil = advice_lines(_advice(), Language.uk)[0]
    bark = advice_lines(_advice(), Language.uk, GrowingMedium.bark)[0]
    assert bark != soil and "ґрунт" in soil and "ґрунт" not in bark


async def test_two_level_taps_on_one_check_card_are_both_recorded(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant)))
    reads = [
        b.callback_data
        for b in h.buttons(ADMIN)
        if b.callback_data and b.callback_data.startswith("prd:")
    ]
    assert len(reads) >= 2
    message_id = h.screen(ADMIN).message_id
    for data in (reads[0], reads[-1]):  # both buttons of the same card, same revision
        h.session.callback(ADMIN, message_id, data)
        await go(h)
    levels = {ReadCb.unpack(d).level for d in (reads[0], reads[-1])}
    got = {r.level for r in await h.world.services.care.readings(plant)}
    assert len(levels) == 2 and got == levels


def _plan(today: date, started: date) -> PlanView:
    def step(day: int) -> PlanStepView:
        return PlanStepView(
            day_offset=day,
            due_on=started + timedelta(days=day),
            action=DiagnosisAction.observe,
            wording=f"Step {day}",
            observation=None,
            held=False,
            held_reason=None,
            occurrence_id=None,
        )

    return PlanView(
        plant_id=PlantId(1),
        plan_kind=PlanKind.rescue,
        health_log_id=None,
        diagnosis_id=None,
        starts_on=started,
        steps=(step(0), step(7)),
        standing_instructions=None,
    )


def test_a_plan_made_today_reads_today_and_day_n() -> None:
    day = date(2026, 12, 1)
    assert plan_view_blocks(_plan(day, day), "H", day) == [
        "H",
        "• Today: Step 0",
        "• Day 7: Step 7",
    ]


def test_an_older_plan_does_not_call_its_first_step_today() -> None:
    started = date(2026, 12, 1)
    blocks = plan_view_blocks(_plan(started, started), "H", date(2026, 12, 6))
    assert not any("Today" in b for b in blocks)
    assert blocks == ["H", "• Tue 1 Dec: Step 0", "• Tue 8 Dec: Step 7"]
    assert plan_view_blocks(_plan(started, started), "H", date(2026, 12, 8))[2].startswith(
        "• Today"
    )


async def test_a_diagnosis_that_fails_on_a_gone_plant_does_not_leave_triage_busy(
    plants_harness: Harness,
) -> None:
    h = plants_harness

    async def gone(request: DiagnosisRequest, actor: Actor) -> Any:
        raise NotFound("plant", request.plant_id)

    h.ai.intelligence.diagnose = gone  # type: ignore[method-assign]
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pt", TriageParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Wet")
    await h.tap_and_pump(ADMIN, "Diagnose now")
    state = await flow_state(h)
    assert state is None or "busy" not in state, state


async def test_two_albums_sent_together_into_triage_are_both_kept(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pt", TriageParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Moist")
    h.session.album(ADMIN, 1)
    h.session.album(ADMIN, 1)
    await go(h)
    tri = (await FlowStore(h.app.container).data(ADMIN))["tri"]
    stored = await h.world.services.photos.attachments(plant, limit=10)
    assert len(stored) == 2 and sorted(tri["photo_ids"]) == sorted(int(a.id) for a in stored)


async def test_the_check_screen_names_the_bark_for_a_bark_plant_in_ukrainian(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    await members_in_ukrainian(h, ADMIN)
    plant = await h.world.services.inventory.plant(PlantId(h.ids["orchid"]))
    assert plant.medium is GrowingMedium.bark
    guarded = h.world.engine.guarded_advice

    async def check_first(*args: Any, **kwargs: Any) -> Any:
        advice = await guarded(*args, **kwargs)
        return advice.model_copy(update={"action": DecisionAction.check_first})

    h.world.engine.guarded_advice = check_first  # type: ignore[method-assign]
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant.id)))
    reading = next(b.text for b in h.buttons(ADMIN) if (b.callback_data or "").startswith("prd:"))
    await h.tap_and_pump(ADMIN, reading)
    text = h.screen(ADMIN).text
    assert "Спершу перевірити кору" in text and "ґрунт" not in text


def test_a_held_water_action_on_a_diagnosis_card_names_the_bark_for_a_bark_plant() -> None:
    advice: Any = SimpleNamespace(action=DecisionAction.check_first, feed=FeedAdvice.full)
    args = (DiagnosisAction.water, "Give it a good soak.", advice, Language.en)
    assert action_line(*args, GrowingMedium.bark) == "Check the bark first"
    assert action_line(*args) == "Check the soil first"


async def test_the_diagnosis_card_names_the_bark_for_a_bark_plant(plants_harness: Harness) -> None:
    h = plants_harness
    plant = PlantId(h.ids["orchid"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, pack_screen("pt", TriageParams(plant_id=plant)))
    h.ai.arrange.script("diagnose", ok(watering_output()))
    await h.tap_and_pump(ADMIN, "Next")
    await h.tap_and_pump(ADMIN, "Cannot check now")
    await h.tap_and_pump(ADMIN, "Diagnose now")
    assert (await h.world.engine.guarded_advice(plant)).action is DecisionAction.check_first
    (card,) = cards(h)
    assert "Check the bark first" in card.text and "Check the soil first" not in card.text
