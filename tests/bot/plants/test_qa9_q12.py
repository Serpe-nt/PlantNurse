"""QA round 9, batch Q12: the check card keeps what stands after Watered and Undo, and stale buttons say so."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.bot.nudges.render import evidence_line
from plantnurse.bot.plants.callbacks import ReadCb
from plantnurse.bot.plants.readings import stale_text
from plantnurse.bot.ui.callbacks import pack_screen
from plantnurse.domain.bot_framework import CheckSoilParams, SoilWalkParams
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import DecisionAction, EvidenceKind, Language, ReadingLevel
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.services import Evidence
from tests.bot.plants.conftest import ADMIN, Harness, press


async def _dry_card(h: Harness, key: str = "monstera") -> PlantId:
    await h.make_due(key)
    h.session.text(ADMIN, "/start")
    await h.pump()
    plant = PlantId(h.ids[key])
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant)))
    await h.tap_and_pump(ADMIN, "Dry")
    return plant


def _labels(h: Harness) -> list[str]:
    return [b.text for b in h.buttons(ADMIN)]


async def test_a_watering_tapped_late_keeps_its_own_undo_window_on_the_walk(
    plants_harness: Harness,
) -> None:
    """M034: a reading at T and Watered at T+9 min: at T+11 min the walk still shows the watering and its Undo."""
    h = plants_harness
    await _dry_card(h)
    h.clock.advance(timedelta(minutes=9))
    await h.tap_and_pump(ADMIN, "Watered")
    h.clock.advance(timedelta(minutes=2))
    await press(h, ADMIN, pack_screen("pw", SoilWalkParams(room_id=RoomId(h.ids["living_room"]))))
    assert "Watered" in h.screen(ADMIN).text
    assert any("Undo watering" in label for label in _labels(h))


async def test_undo_of_the_reading_keeps_the_watering_it_led_to(plants_harness: Harness) -> None:
    """B022: the watering stands after Undo reading, so the card still shows it and its Undo."""
    h = plants_harness
    plant = await _dry_card(h)
    await h.tap_and_pump(ADMIN, "Watered")
    await h.tap_and_pump(ADMIN, "Undo reading")
    assert await h.world.services.care.readings(plant) == ()
    assert await h.world.services.care.entries(plant)  # the watering was not voided
    text = h.screen(ADMIN).text
    assert "Watered. Thank you." in text, text
    assert "Recorded" not in text
    labels = _labels(h)
    assert "↩ Undo watering" in labels and "↩ Undo reading" not in labels, labels


async def test_undo_of_the_watering_keeps_the_reading_and_offers_watered_again(
    plants_harness: Harness,
) -> None:
    """TG-4: after Undo watering the card is the Dry reading with Watered, not the blank question."""
    h = plants_harness
    plant = await _dry_card(h)
    await h.tap_and_pump(ADMIN, "Watered")
    await h.tap_and_pump(ADMIN, "Undo watering")
    assert await h.world.services.care.entries(plant) == ()
    text = h.screen(ADMIN).text
    assert "Recorded: Dry" in text, text
    assert "How does the soil feel" not in text
    labels = _labels(h)
    assert "💧 Watered" in labels and "↩ Undo reading" in labels, labels
    await h.tap_and_pump(ADMIN, "Watered")  # a new entry, not a duplicate reading
    assert len(await h.world.services.care.entries(plant)) == 1
    assert len(await h.world.services.care.readings(plant)) == 1


async def test_a_ready_reading_drops_the_estimate_made_before_it(
    plants_harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TG-3: the engine still projects the pre-reading day (next_on and an estimate); beside a ready
    reading the Now line and the task sheet's evidence line leave both out."""
    h = plants_harness
    engine = h.world.engine
    real = engine.guarded_advice

    async def projected(plant_id: PlantId, *, lang: Language = Language.en) -> GuardedAdvice:
        advice = await real(plant_id, lang=lang)
        estimate = Evidence(
            kind=EvidenceKind.estimate,
            summary="probably ready by Sat 26 Dec (estimate)",
            happened_at=None,
            member_id=None,
            is_estimate=True,
            record_ref=None,
        )
        return advice.model_copy(update={"next_on": date(2026, 12, 26), "estimates": (estimate,)})

    monkeypatch.setattr(engine, "guarded_advice", projected)
    plant = await _dry_card(h)
    text = h.screen(ADMIN).text
    now_line = next(line for line in text.splitlines() if "Now:" in line)
    assert "Dec" not in now_line and "estimate" not in now_line.lower(), now_line
    advice = await projected(plant)
    assert advice.action is DecisionAction.water and advice.evidence[0].kind is EvidenceKind.reading
    line = evidence_line(advice)
    assert line is not None and "probably ready" not in line, line


async def test_a_walk_button_the_check_has_outgrown_is_stale_not_an_error(
    plants_harness: Harness,
) -> None:
    """B019: a level the check no longer offers is answered with the stale-button line, nothing recorded."""
    h = plants_harness
    plant = PlantId(h.ids["monstera"])
    h.session.text(ADMIN, "/start")
    await h.pump()
    wording = await h.world.advisor.check_wording(plant)
    assert wording is not None
    unoffered = next(
        level for level in ReadingLevel if all(a.level is not level for a in wording.answers)
    )
    rev = (await h.world.services.inventory.plant(plant)).care_state_revision
    await press(h, ADMIN, pack_screen("pk", CheckSoilParams(plant_id=plant)))
    await press(h, ADMIN, ReadCb(plant_id=plant, level=unoffered, rev=rev).pack())
    text = h.screen(ADMIN).text
    assert "out of date" in text and "Something went wrong" not in text, text
    assert await h.world.services.care.readings(plant) == ()


def test_a_stale_done_line_drawn_after_midnight_names_its_day() -> None:
    """B038: done on the 17th, drawn on the 18th (household day): the date is named."""
    marker = {
        "kind": "already",
        "who": "Anna",
        "time": "23:58",
        "on": date(2026, 12, 17).isoformat(),
        "seen": date(2026, 12, 17).isoformat(),
        "state": "done",
        "care_kind": None,
    }
    assert stale_text(Language.en, marker, date(2026, 12, 18)) == (
        "Anna already did this on Thu 17 Dec at 23:58."
    )
    assert stale_text(Language.en, marker, date(2026, 12, 17)) == "Anna already did this at 23:58."
    assert (
        stale_text(Language.en, marker) == "Anna already did this at 23:58."
    )  # drawn the day it was answered
