"""QA round 9, batch Q08: profile rebuild guards, history Void labels, report status words."""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

from plantnurse.bot.insights.callbacks import WrongAct, WrongCb
from plantnurse.bot.insights.health_report import report_lines
from plantnurse.domain.actor import member_actor
from plantnurse.domain.care_advisor import MonthlyReport, ReportPlant
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    Language,
    PlantStatus,
    ReadingLevel,
    ReportTrend,
    Role,
)
from plantnurse.domain.ids import MemberId, PlantId, SpeciesKey
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.insights.conftest import ADMIN, Harness, labels, press, prime_render
from tests.bot.insights.test_card import MONSTERA, open_card
from tests.bot.insights.test_history import FERN, open_history


async def test_a_name_only_plant_is_refused_before_any_paid_rebuild(ih: Harness) -> None:
    seen: list[str] = []
    inventory = ih.world.services.inventory
    real = inventory.plant

    async def plant(plant_id: PlantId) -> Any:
        found = await real(plant_id)
        return found.model_copy(update={"species_key": None, "species_name": "Swiss cheese plant"})

    inventory.plant = plant  # type: ignore[method-assign]

    async def regenerate(name: str, note: str, actor: object) -> object:
        seen.append(name)
        raise AssertionError("no paid call for a plant without a species key")

    ih.ai.species.regenerate_with_note = regenerate  # type: ignore[method-assign,assignment]
    await open_card(ih, ADMIN, MONSTERA)
    await press(ih, ADMIN, WrongCb(act=WrongAct.ask, plant_id=MONSTERA).pack())
    assert "looks wrong" not in ih.screen(ADMIN).text  # refused: no note screen
    ih.session.text(ADMIN, "It wants less light")
    with contextlib.suppress(AssertionError):
        await ih.pump()
    assert seen == []


async def test_cancel_during_the_rebuild_keeps_the_admin_on_the_card(ih: Harness) -> None:
    gate = asyncio.Event()
    seen: list[str] = []
    species = ih.ai.species

    async def regenerate(name: str, note: str, actor: object) -> object:
        seen.append(note)
        await gate.wait()
        current = await species.get(SpeciesKey("monstera deliciosa"))
        assert current is not None
        rebuilt = current.model_copy(update={"version": current.version + 1, "reviewed": False})
        species.put(rebuilt)
        return rebuilt

    ih.ai.species.regenerate_with_note = regenerate  # type: ignore[method-assign,assignment]
    await open_card(ih, ADMIN, MONSTERA)
    await press(ih, ADMIN, WrongCb(act=WrongAct.ask, plant_id=MONSTERA).pack())
    ih.session.text(ADMIN, "It wants much less light than that")
    for _ in range(200):
        if seen:
            break
        await asyncio.sleep(0.005)
    assert len(seen) == 1
    ih.session.callback(
        ADMIN,
        ih.screen(ADMIN).message_id,
        WrongCb(act=WrongAct.cancel, plant_id=MONSTERA).pack(),
    )
    for _ in range(400):
        ih.clock.advance(timedelta(seconds=2))
        await asyncio.sleep(0.005)
        if any("Light" in x for x in labels(ih, ADMIN)):
            break
    gate.set()
    for _ in range(400):
        ih.clock.advance(timedelta(seconds=2))
        await asyncio.sleep(0.005)
    await ih.pump()
    assert any("Light" in x for x in labels(ih, ADMIN)), [b.text for b in ih.buttons(ADMIN)]


async def test_void_buttons_for_entries_recorded_by_another_member_keep_kind_and_reading(
    ih: Harness,
) -> None:
    care = ih.world.services.care
    anna = MemberId(ih.ids["anna"])
    alex = member_actor(MemberId(ih.ids["alex"]), Role.admin)
    await care.log_care(alex, PlantId(FERN), CareInput(kind=CareKind.water, member_id=anna))
    await care.record_reading(
        alex,
        PlantId(FERN),
        ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry, member_id=anna),
    )
    await prime_render(ih, FERN)
    text = await open_history(ih, ADMIN)
    shown = [x for x in labels(ih, ADMIN) if "Void" in x]
    assert any("Void: Watered" in x for x in shown), shown
    assert any("Void: Soil check" in x for x in shown), shown
    assert len(set(shown)) == len(shown), shown
    assert "Alex" in text  # who recorded it still shows in the entry text


def test_an_unchanged_plant_in_the_report_names_its_status_in_both_languages() -> None:
    plant = ReportPlant(
        plant_id=PlantId(1),
        name="Fern",
        trend=ReportTrend.stable,
        status_start=PlantStatus.critical,
        status_end=PlantStatus.critical,
        declining_two_months=False,
    )
    changed = plant.model_copy(update={"status_start": PlantStatus.stressed})
    for lang, word in ((Language.en, "critical"), (Language.uk, "критичному")):
        report = MonthlyReport(
            month="2026-11",
            built_at=datetime(2026, 12, 1, tzinfo=UTC),
            plants=(plant, changed),
            status_changes=(),
            risks_opened=(),
            risks_closed=(),
            done_on_time=0,
            done_late=0,
            skipped=0,
            headline="h",
        )
        lines, _page, _pages = report_lines(report, 0, lang)
        fern = [line for line in lines if "Fern" in line]
        assert word in fern[0], fern[0]  # unchanged: mark plus word
        assert fern[1].count(word) == 1, fern[1]  # changed: the change clause already has it
