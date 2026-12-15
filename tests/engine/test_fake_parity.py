"""FakeEngine where the contract suites have no arrange hook: lapse in Upcoming (care-rules.md 7.11,
engine.md rule 9) and the generic profile as the unknown class (rule 12). The real engine's side is
covered in tests/engine/nudge_planning/test_qa3.py and the conformance suites."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.enums import (
    GrowingMedium,
    NudgeKind,
    PlantStatus,
    ProfileSource,
    TaskKind,
    TaskOrigin,
    WateringSensitivity,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import (
    CareItem,
    CareMessageContent,
    DeliverySent,
    NewNudge,
    PageSent,
    RoomGroup,
)
from tests.fakes.plugin_core import FakeWorld

DAY = timedelta(days=1)


async def _released_round(
    w: FakeWorld, n: int, occurrence_id: OccurrenceId, plant_id: PlantId, *, sent: bool
) -> None:
    admin = await w.admin()
    assert admin.member_id is not None
    day = w.services.store.today() + n * DAY
    item = CareItem(
        occurrence_id=occurrence_id,
        plant_id=plant_id,
        room_id=None,
        kind=TaskKind.rotate,
        origin=TaskOrigin.recurrence,
        must_do=False,
        alert=False,
        care_state_revision=0,
    )
    nudge = await w.nudges.create(
        NewNudge(
            kind=NudgeKind.care_message,
            local_date=day,
            idempotency_key=f"fake-lapse-{n}",
            plant_id=None,
            content=CareMessageContent(
                local_date=day, weather=None, rooms=(RoomGroup(room_id=None, items=(item,)),)
            ),
            release_at=w.clock.now(),
            recipients=(admin.member_id,),
        )
    )
    await w.nudges.release(nudge.id)
    if sent:
        (delivery,) = await w.nudges.deliveries(nudge.id)
        await w.nudges.begin_attempt(delivery.id)
        page = PageSent(page_no=1, chat_id=1, message_id=n + 1, occurrence_ids=(occurrence_id,))
        await w.nudges.record_outcome(delivery.id, DeliverySent(pages=(page,)))


async def _gardener_chore(w: FakeWorld) -> tuple[PlantId, OccurrenceId]:
    arrange = w.engine_arrange
    pid = await arrange.plant(
        medium=GrowingMedium.soil,
        sensitivity=WateringSensitivity.average,
        status=PlantStatus.healthy,
    )
    stressed = await arrange.plant(
        medium=GrowingMedium.soil,
        sensitivity=WateringSensitivity.average,
        status=PlantStatus.stressed,
    )
    await arrange.occurrence(
        stressed, TaskKind.water, w.services.store.today()
    )  # a care day each day
    chore = await arrange.occurrence(
        pid, TaskKind.rotate, w.services.store.today(), origin=TaskOrigin.recurrence
    )
    return pid, chore


async def test_the_fake_upcoming_skips_a_lapsing_item_from_the_cut_over_day_on(
    fake_services: FakeWorld,
) -> None:
    w = fake_services
    pid, chore = await _gardener_chore(w)
    day = w.services.store.today()
    for n in range(3):
        await _released_round(w, n, chore, pid, sent=True)
    w.clock.advance(3 * DAY)
    third = day + 3 * DAY
    assert (
        chore in (await w.engine.upcoming(third, 1)).days[0].occurrence_ids
    )  # no cut-over day yet
    w.engine.lapse_since = day + DAY  # only two rounds count: day 1 and day 2
    assert chore in (await w.engine.upcoming(third, 1)).days[0].occurrence_ids
    w.engine.lapse_since = day
    assert chore not in (await w.engine.upcoming(third, 1)).days[0].occurrence_ids


async def test_the_fake_counts_only_delivered_rounds(fake_services: FakeWorld) -> None:
    w = fake_services
    pid, chore = await _gardener_chore(w)
    day = w.services.store.today()
    w.engine.lapse_since = day
    for n in range(3):
        await _released_round(w, n, chore, pid, sent=False)  # released, received by nobody
    w.clock.advance(3 * DAY)
    assert chore in (await w.engine.upcoming(day + 3 * DAY, 1)).days[0].occurrence_ids


async def test_the_fake_reads_a_generic_source_profile_as_the_unknown_class(
    fake_services: FakeWorld,
) -> None:
    w = fake_services
    pid = await w.engine_arrange.plant(
        medium=GrowingMedium.soil,
        sensitivity=WateringSensitivity.average,
        status=PlantStatus.healthy,
    )
    assert await w.engine.class_of(pid) is WateringSensitivity.average
    key = (await w.services.inventory.plant(pid)).species_key
    assert key is not None
    stored = await w.profiles.get(key)
    assert stored is not None
    w.profiles.put(stored.model_copy(update={"source": ProfileSource.generic}))
    assert await w.engine.class_of(pid) is None  # engine.md rule 12
