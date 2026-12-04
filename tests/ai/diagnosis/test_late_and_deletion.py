"""Acceptance 10 to 12: late results are stored and not applied, a result delivered twice is stored once,
and derived data goes when its photo or plant goes."""

from __future__ import annotations

import asyncio
from typing import Any, NamedTuple

from sqlalchemy import func, select

from plantnurse.ai.analyses import AnalysisKey  # noqa: F401
from plantnurse.db.models.ai import AnalysisRow, DossierRow, SpeciesProfileRow
from plantnurse.domain.ai import DiagnosisRequest, DiagnosisResult, RescuePlanResult
from plantnurse.domain.enums import PhotoSize, PlantStatus, SecondOpinionReason
from plantnurse.domain.events import PhotoDeletedEvent, PlantPurgedEvent
from plantnurse.domain.ids import ProtocolId, SpeciesKey
from tests.ai.diagnosis.conftest import Rig
from tests.fakes.ai_routes import HELPER
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import diagnose_output, rescue_output, second_opinion_output


async def waiting(rig: Rig, route: str) -> None:
    for _ in range(200):
        if rig.calls(route):
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the call never reached the client")


async def count(rig: Rig, table: Any) -> int:
    async with rig.db.session() as session:
        return int((await session.execute(select(func.count()).select_from(table))).scalar_one())


class Stored(NamedTuple):
    plant_id: int | None
    superseded: bool
    applied: bool
    image_hashes: list[str]


async def analyses(rig: Rig) -> list[Stored]:
    async with rig.db.session() as session:
        rows = (await session.execute(select(AnalysisRow))).scalars().all()
        return [Stored(r.plant_id, r.superseded, r.applied, list(r.image_hashes)) for r in rows]


async def test_a_diagnosis_that_comes_back_after_the_plant_changed_is_stored_not_applied(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern", status=PlantStatus.healthy)
    await rig.dossiers.ensure(plant)
    dossier_before = await rig.dossiers.get(plant)
    rig.fake.script("diagnose", ok(diagnose_output()))
    gate = rig.fake.hold("diagnose")
    task = asyncio.create_task(rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER))
    await waiting(rig, "diagnose")
    await rig.services.inventory.set_species(rig.admin, plant, SpeciesKey("ficus"), "Ficus", 0.9)
    gate.release()
    result = await task
    assert isinstance(result, DiagnosisResult) and result.superseded is True
    assert result.diagnosis_id is None
    assert await rig.services.health.diagnoses(plant) == ()  # not applied
    assert (await rig.services.inventory.plant(plant)).status is PlantStatus.healthy
    assert await rig.dossiers.get(plant) == dossier_before  # the dossier did not move
    (row,) = await analyses(rig)
    assert row.superseded is True and row.applied is False  # kept for its cost


async def test_a_diagnosis_in_flight_with_no_change_is_applied(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("diagnose", ok(diagnose_output()))
    gate = rig.fake.hold("diagnose")
    task = asyncio.create_task(rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER))
    await waiting(rig, "diagnose")
    gate.release()
    result = await task
    assert isinstance(result, DiagnosisResult) and result.superseded is False
    assert len(await rig.services.health.diagnoses(plant)) == 1


async def test_the_same_request_twice_at_once_is_one_call_one_row_one_record(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    photo = await rig.photo(plant)
    rig.fake.script("diagnose", ok(diagnose_output()), repeat=True)
    gate = rig.fake.hold("diagnose")
    request = DiagnosisRequest(plant_id=plant, attachment_ids=(photo,))
    a = asyncio.create_task(rig.intelligence.diagnose(request, HELPER))
    b = asyncio.create_task(rig.intelligence.diagnose(request, HELPER))
    await waiting(rig, "diagnose")
    await asyncio.sleep(0.05)
    gate.release()
    first, second = await a, await b
    assert isinstance(first, DiagnosisResult) and isinstance(second, DiagnosisResult)
    assert rig.calls("diagnose") == 1
    assert first.diagnosis_id == second.diagnosis_id
    assert len(await analyses(rig)) == 1 and len(await rig.services.health.diagnoses(plant)) == 1


async def test_a_stored_result_with_no_health_record_is_repaired_without_a_call(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("diagnose", ok(diagnose_output()))
    await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    # the process died between the store and the record: drop the Health record, keep the analyses row
    rig.services.health.s.diagnoses.clear()
    again = await rig.intelligence.diagnose(DiagnosisRequest(plant_id=plant), HELPER)
    assert isinstance(again, DiagnosisResult) and again.from_cache is True
    assert rig.calls("diagnose") == 1 and len(await rig.services.health.diagnoses(plant)) == 1


async def test_a_rescue_plan_that_comes_back_after_recovery_is_stored_not_applied(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("rescue_plan", ok(rescue_output()))
    gate = rig.fake.hold("rescue_plan")
    task = asyncio.create_task(rig.intelligence.rescue_plan(plant, ProtocolId(1), rig.admin))
    await waiting(rig, "rescue_plan")
    await rig.services.health.set_status(
        rig.admin,
        plant,
        PlantStatus.healthy,
        reason="recovered",
        source=__import__("plantnurse.domain.enums", fromlist=["x"]).StatusSource.admin,
    )
    gate.release()
    result = await task
    assert isinstance(result, RescuePlanResult) and result.superseded is True
    assert await rig.services.health.plans(plant) == ()
    assert (await rig.dossiers.ensure(plant)).standing_instructions is None
    (row,) = await analyses(rig)
    assert row.superseded is True and row.applied is False


async def test_a_second_opinion_late_result_is_stored_not_applied(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    rig.fake.script("rescue_plan", ok(second_opinion_output(True)))
    gate = rig.fake.hold("rescue_plan")
    task = asyncio.create_task(
        rig.intelligence.second_opinion(plant, SecondOpinionReason.admin_request, rig.admin)
    )
    await waiting(rig, "rescue_plan")
    await rig.services.inventory.set_species(rig.admin, plant, SpeciesKey("ficus"), "Ficus", 0.9)
    gate.release()
    result = await task
    assert getattr(result, "superseded", None) is True
    assert await rig.services.health.plans(plant) == ()


# -- deletion --------------------------------------------------------------------------------------
async def test_a_deleted_photo_discards_the_analyses_built_on_it(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    kept, gone = await rig.photo(plant, (9, 9, 9)), await rig.photo(plant, (200, 10, 10))
    rig.fake.script("diagnose", ok(diagnose_output()), repeat=True)
    await rig.intelligence.diagnose(
        DiagnosisRequest(plant_id=plant, attachment_ids=(kept,)), HELPER
    )
    await rig.intelligence.diagnose(
        DiagnosisRequest(plant_id=plant, attachment_ids=(gone,)), HELPER
    )
    assert len(await analyses(rig)) == 2
    stored = await rig.services.photos.stored(gone, PhotoSize.px2576)
    event = PhotoDeletedEvent(
        occurred_at=rig.clock.now(),
        attachment_id=gone,
        plant_id=plant,
        blob_hashes=(stored.sha256,),
        blob_deleted=True,
    )
    await rig.deletion.photo_deleted(event)
    await rig.deletion.photo_deleted(event)  # a repeat finds nothing
    left = await analyses(rig)
    assert len(left) == 1 and stored.sha256 not in left[0].image_hashes


async def test_a_purged_plant_takes_its_dossier_and_analyses_and_leaves_species_profiles(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    other = await rig.plant("Basil")
    photo = await rig.photo(plant)
    rig.fake.script("diagnose", ok(diagnose_output()), repeat=True)
    await rig.intelligence.diagnose(
        DiagnosisRequest(plant_id=plant, attachment_ids=(photo,)), HELPER
    )
    await rig.intelligence.diagnose(DiagnosisRequest(plant_id=other), HELPER)
    await rig.species_profile()
    assert await count(rig, DossierRow) == 2 and await count(rig, AnalysisRow) == 2
    stored = await rig.services.photos.stored(photo, PhotoSize.px2576)
    event = PlantPurgedEvent(
        occurred_at=rig.clock.now(), plant_id=plant, blob_hashes=(stored.sha256,)
    )
    await rig.deletion.plant_purged(event)
    await rig.deletion.plant_purged(event)
    assert await rig.dossiers.get(plant) is None and await rig.dossiers.get(other) is not None
    assert [r.plant_id for r in await analyses(rig)] == [int(other)]
    assert await count(rig, SpeciesProfileRow) >= 1
