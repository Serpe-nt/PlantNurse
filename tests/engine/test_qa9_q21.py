"""QA round 9, batch Q21: advisor spend in evaluation jobs, genus profile subscribers, amounts."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace as NS
from typing import Any

from plantnurse.domain.enums import (
    DecisionAction,
    DecisionSource,
    PhotoSource,
    PlantStatus,
    Urgency,
)
from plantnurse.domain.events import PhotoAddedEvent, SpeciesProfileChangedEvent
from plantnurse.domain.ids import AttachmentId, MemberId, PlantId, SpeciesKey
from plantnurse.domain.services import Inventory
from plantnurse.engine.evaluation.decide import Proposal, build_decision
from plantnurse.engine.evaluation.jobs import EvaluationJobs, profile_serves
from plantnurse.events import emit
from tests.engine.support import past_calibration


async def test_care_event_during_morning_run_does_not_ask_the_advisor_twice(
    bare_world: Any,
) -> None:
    w = bare_world
    plants = [await past_calibration(w) for _ in range(3)]
    late = plants[2]
    fired = False

    async def during(state: Any) -> None:
        nonlocal fired
        if not fired:
            fired = True
            await w.jobs.request(late)  # a care event while the first advisor call is in flight

    w.advisor.during = during
    w.advisor.delay = 0.05
    await w.jobs.run_morning(w.clock.now())
    asked = [pid for pid, _ in w.advisor.calls]
    assert asked.count(late) == 1
    current = await w.store.current(late, w.today)
    assert current is not None and current.source is DecisionSource.ai


async def _photo_added(w: Any, plant: PlantId) -> None:
    async with w.db.transaction() as session:
        await emit(
            session,
            PhotoAddedEvent(
                occurred_at=w.clock.now(),
                attachment_id=AttachmentId(1),
                plant_id=plant,
                source=PhotoSource.timeline,
                uploader_id=MemberId(1),
            ),
        )
    await w.drain()


async def test_a_photo_with_unchanged_inputs_makes_no_advisor_call(bare_world: Any) -> None:
    w = bare_world
    plant = await past_calibration(w)
    await w.drain()  # the arranging events are delivered before the baseline is taken
    await w.jobs.run_morning(w.clock.now())
    await w.drain()
    baseline = len(w.advisor.calls)
    assert baseline >= 1
    w.clock.set(w.clock.now() + timedelta(hours=2))  # past the 30-minute collapse window
    await _photo_added(w, plant)
    assert len(w.advisor.calls) == baseline


async def test_a_photo_after_a_real_change_still_asks_the_advisor(bare_world: Any) -> None:
    w = bare_world
    plant = await past_calibration(w)
    await w.drain()
    await w.jobs.run_morning(w.clock.now())
    await w.drain()
    w.clock.set(w.clock.now() + timedelta(hours=2))
    now = w.clock.now()
    # a care entry changes the hash; its own event is not delivered, only the photo's is
    await w.watering(plant, happened_at=now, recorded_at=now)
    before = len(w.advisor.calls)
    await _photo_added(w, plant)
    assert len(w.advisor.calls) == before + 1  # a changed input is asked about, never skipped


async def test_a_profile_change_asks_the_advisor_even_when_the_hash_is_unchanged(
    bare_world: Any,
) -> None:
    w = bare_world
    plant = await past_calibration(w)
    await w.drain()
    await w.jobs.run_morning(w.clock.now())
    await w.drain()
    before = len(w.advisor.calls)
    w.clock.set(w.clock.now() + timedelta(hours=2))
    row = await w.inventory.plant(plant)
    # the dossier holds profile fields the input hash does not cover, so a profile change re-asks
    await w.jobs.on_species_profile_changed(
        SpeciesProfileChangedEvent(
            occurred_at=w.clock.now(),
            species_key=SpeciesKey(str(row.species_key)),
            version=2,
            reason="regenerated",
        )
    )
    assert len(w.advisor.calls) == before + 1


async def test_reevaluation_retries_after_a_failed_advice(bare_world: Any) -> None:
    w = bare_world
    plant = await past_calibration(w)
    w.advisor.unavailable = True
    await w.jobs.run_morning(w.clock.now())
    w.advisor.unavailable = False
    w.clock.set(w.clock.now() + timedelta(hours=2))
    await _photo_added(w, plant)  # the earlier answer was a fallback: ask again
    assert len(w.advisor.calls) == 2


def test_profile_serves_the_genus_and_the_exact_key() -> None:
    assert profile_serves("monstera deliciosa", "monstera")
    assert profile_serves("monstera", "monstera")
    assert profile_serves("monstera deliciosa", "monstera deliciosa")
    assert not profile_serves("monstera deliciosa", "monstera adansonii")
    assert not profile_serves("ficus lyrata", "monstera")
    assert not profile_serves(None, "monstera")


async def test_genus_profile_change_reevaluates_species_plants() -> None:
    species = NS(id=PlantId(1), species_key=SpeciesKey("monstera deliciosa"))
    other = NS(id=PlantId(2), species_key=SpeciesKey("ficus lyrata"))
    unknown = NS(id=PlantId(3), species_key=None)

    class Inv:
        async def plants(self, **_kw: object) -> tuple[object, ...]:
            return (species, other, unknown)

    class Deps:
        def get(self, typ: object) -> Inv:
            assert typ is Inventory
            return Inv()

    jobs = EvaluationJobs(NS(clock=None), NS(deps=Deps()))  # type: ignore[arg-type]
    requested: list[PlantId] = []

    async def record(plant_id: PlantId) -> None:
        requested.append(plant_id)

    jobs.request = record  # type: ignore[method-assign]
    event = SpeciesProfileChangedEvent(
        occurred_at=datetime(2026, 12, 17, 9, 0, tzinfo=UTC),
        species_key=SpeciesKey("monstera"),
        version=2,
        reason="regenerated",
    )
    await jobs.on_species_profile_changed(event)
    assert requested == [PlantId(1)]


def _advice(range_ml: tuple[int, int] | None) -> Any:
    return NS(
        action=DecisionAction.water,
        holds=(),
        next_on=date(2026, 10, 15),
        plant_id=1,
        plant_revision=1,
        care_state_revision=1,
        technique="Soak.",
        amount_ml=None,
        amount_range_ml=range_ml,
    )


def _decide(range_ml: tuple[int, int] | None, amount: int) -> Any:
    now = datetime(2026, 10, 15, 9, tzinfo=UTC)
    proposal = Proposal(
        source=DecisionSource.ai,
        action=DecisionAction.water,
        due_in_days=0,
        urgency=Urgency.routine,
        amount_ml=amount,
        technique_hint=None,
        reason="Dry.",
        confidence=0.6,
        review_in_days=3,
    )
    return build_decision(
        proposal=proposal,
        advice=_advice(range_ml),
        verdict=NS(reason=None, guard=None),  # type: ignore[arg-type]
        status=PlantStatus.healthy,
        today=now.date(),
        now=now,
        input_hash="h",
    )


def test_model_amount_is_dropped_when_the_technique_has_no_amount() -> None:
    decision, clamps = _decide(None, 800)
    assert decision.amount_ml is None
    assert "amount_ml" in clamps


def test_model_amount_is_still_clamped_to_the_technique_range() -> None:
    decision, clamps = _decide((100, 200), 800)
    assert decision.amount_ml == 300
    assert "amount_ml" in clamps
    decision, clamps = _decide((100, 200), 150)
    assert decision.amount_ml == 150
    assert "amount_ml" not in clamps
