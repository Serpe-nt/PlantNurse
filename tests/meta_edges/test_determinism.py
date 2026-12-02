"""The fakes give the same output for the same input, run after run."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from plantnurse.clock import ManualClock
from plantnurse.domain.enums import RenderKind
from plantnurse.domain.ids import PlantId
from tests.fakes.art import FakeArtLibrary
from tests.fakes.factories_edges import (
    decision_result,
    diagnose_output,
    evaluation_state,
    generic_species_profile,
    identify_output,
    species_output,
    species_profile,
    weather_hours,
)
from tests.fakes.render import FakeRender

START = datetime(2026, 6, 15, 12, 0, tzinfo=UTC)


def test_factories_repeat_exactly() -> None:
    state = evaluation_state(PlantId(1))
    first = (
        state,
        decision_result(state),
        species_profile(),
        generic_species_profile(),
        species_output(),
        diagnose_output(),
        identify_output(0.9, 0.4),
        weather_hours(START, 5),
    )
    state2 = evaluation_state(PlantId(1))
    second = (
        state2,
        decision_result(state2),
        species_profile(),
        generic_species_profile(),
        species_output(),
        diagnose_output(),
        identify_output(0.9, 0.4),
        weather_hours(START, 5),
    )
    assert first == second


async def test_render_bytes_repeat_across_instances(tmp_path: Path) -> None:
    results = []
    for run in ("a", "b"):
        fake = FakeRender(ManualClock(START), tmp_path / run)
        plant = await fake.arrange.plant("Fern", with_photo=True)
        card = await fake.plant_card(plant)
        results.append((card.key, card.path.read_bytes(), card.kind))
    assert results[0] == results[1]
    assert results[0][2] is RenderKind.plant_card


async def test_art_bytes_repeat_across_instances(tmp_path: Path) -> None:
    hashes = []
    for run in ("a", "b"):
        art = FakeArtLibrary(ManualClock(START), tmp_path / run)
        report = await art.generate_missing(art.arrange.actor("admin"))
        hashes.append([a.sha256 for a in report.generated])
    assert hashes[0] == hashes[1]
    assert len(hashes[0]) == 22
