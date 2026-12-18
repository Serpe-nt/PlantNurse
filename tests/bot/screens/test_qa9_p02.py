"""QA round 9, batch P02: the card leaves out a projected day and estimate beside a ready reading."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.enums import DecisionAction, EvidenceKind, Language
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Evidence
from plantnurse.i18n import fmt_date
from tests.bot.conftest import Harness
from tests.bot.screens.test_health_lines import card


def _evidence(kind: EvidenceKind, summary: str, *, estimate: bool) -> Evidence:
    return Evidence(
        kind=kind,
        summary=summary,
        happened_at=None,
        member_id=None,
        is_estimate=estimate,
        record_ref=None,
    )


async def _force(h: Harness, action: DecisionAction, newest: EvidenceKind) -> str:
    """Make the engine answer with a projected day, an estimate and this newest fact."""
    plant = PlantId(h.ids["fern"])
    real = h.world.engine.guarded_advice
    today = h.clock.now().astimezone(ZoneInfo("Europe/Berlin")).date()
    later = today + timedelta(days=4)

    async def forced(plant_id: Any, *, lang: Language = Language.en) -> Any:
        return (await real(plant_id)).model_copy(
            update={
                "action": action,
                "next_on": later,
                "evidence": (_evidence(newest, "Soil reported dry today.", estimate=False),),
                "estimates": (
                    _evidence(EvidenceKind.estimate, "Dry by Sat (estimate)", estimate=True),
                ),
            }
        )

    h.world.engine.guarded_advice = forced  # type: ignore[method-assign]
    assert plant
    return fmt_date(Language.en, later)


async def test_a_ready_reading_leaves_no_projected_day_or_estimate_on_the_card(
    harness: Harness,
) -> None:
    h = harness
    later = await _force(h, DecisionAction.water, EvidenceKind.reading)
    text = await card(h, "Fern")
    line = next(x for x in text.splitlines() if "Next:" in x)
    assert later not in line and "(estimate)" not in line, line
    assert "Soil reported dry today." in text  # the fact stays
    assert "Dry by Sat" not in text  # the estimate made before the reading goes


@pytest.mark.parametrize(
    ("action", "newest"),
    [
        (DecisionAction.water, EvidenceKind.care),  # not a reading: the projection stands
        (DecisionAction.skip, EvidenceKind.reading),  # a reading that says not yet: it stands
    ],
)
async def test_otherwise_the_card_keeps_its_projected_day_and_estimate(
    harness: Harness, action: DecisionAction, newest: EvidenceKind
) -> None:
    h = harness
    later = await _force(h, action, newest)
    text = await card(h, "Fern")
    line = next(x for x in text.splitlines() if "Next:" in x)
    assert later in line and "(estimate)" in line, line
    assert "Dry by Sat" in text
