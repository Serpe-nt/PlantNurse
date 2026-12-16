"""P1, owner choices after QA round 3: no urgent alert for ride-along items, humidity care only where the
air matters, and a cadence question nobody answered is asked again at the chore's next lapse."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    ChoreCadence,
    HumidityNeed,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import OverdueTroublePayload
from plantnurse.domain.services import NewOccurrence
from plantnurse.engine.care_windows.cadence import Cadences
from tests.engine.care_windows.test_p1 import _cold_spell
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.nudge_planning.test_alerts import MONDAY, WEDNESDAY, critical
from tests.engine.nudge_planning.test_backoff import only
from tests.engine.nudge_planning.test_qa3 import day_of_messages, hold_other_chores
from tests.engine.support import AVG, past_calibration

DAY = timedelta(days=1)


# -- 1: ride-along items raise no urgent alert ------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "origin", "source_ref"),
    [
        (TaskKind.photo_request, TaskOrigin.photo_request, "risk_photo:1"),
        (TaskKind.photo_request, TaskOrigin.photo_request, "episode:1"),
        (TaskKind.risk_fix, TaskOrigin.risk_fix, None),
        (TaskKind.intake_question, TaskOrigin.intake_question, None),
        (TaskKind.seasonal_advice, TaskOrigin.seasonal_advice, None),
    ],
)
async def test_a_ride_along_item_of_a_critical_plant_raises_no_urgent_alert(
    nudge_world: NudgeWorld, kind: TaskKind, origin: TaskOrigin, source_ref: str | None
) -> None:
    nw = nudge_world
    nw.quiet_decisions()
    plant = await critical(nw)
    await nw.settle()
    ride = await nw.w.tasks.create(
        SYSTEM,
        NewOccurrence(
            plant_id=plant,
            kind=kind,
            origin=origin,
            due_on=MONDAY,
            earliest_on=MONDAY,
            latest_on=MONDAY,
            idempotency_key="p1:ride",
            source_ref=source_ref,
            payload={"month": "2027-01", "band": "low", "spring_scorch": False, "text": "Dim."}
            if kind is TaskKind.seasonal_advice
            else None,
        ),
    )
    chore = await nw.occurrence(
        plant, TaskKind.rotate, due=MONDAY, latest=MONDAY, origin=TaskOrigin.recurrence
    )
    water = await nw.occurrence(plant, TaskKind.water, due=MONDAY, latest=MONDAY)
    await nw.w.drain()
    await nw.day_at(WEDNESDAY, 6)  # two days past the original latest day
    await nw.day_at(WEDNESDAY, 8)
    raised = {
        n.content.payload.occurrence_id  # type: ignore[union-attr]
        for n in await nw.store.open_alerts(WEDNESDAY)
        if isinstance(n.content.payload, OverdueTroublePayload)  # type: ignore[union-attr]
    }
    assert raised == {chore, water}  # the chore and the watering still escalate
    assert ride.id not in raised
    assert (await nw.w.tasks.get(ride.id)).state in (TaskState.open, TaskState.snoozed)


# -- 2: humidity care only where the humidity need is medium or high -------------------------------


async def _set_humidity_need(nw: NudgeWorld, plant: PlantId, need: HumidityNeed) -> None:
    key = (await nw.w.inventory.plant(plant)).species_key
    assert key is not None
    profile = await nw.w.book.get(key)
    assert profile is not None
    nw.w.book.put(profile.model_copy(update={"humidity_need": need}))


async def test_an_open_humidity_item_of_a_low_need_plant_is_withdrawn_before_it_can_lapse(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    await _cold_spell(nw.w)  # the heating season: humidity care applies to the plants that need it
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    cactus = await past_calibration(nw.w, sensitivity=AVG)
    fern = await past_calibration(nw.w, sensitivity=AVG)
    await _set_humidity_need(nw, cactus, HumidityNeed.low)
    await _set_humidity_need(nw, fern, HumidityNeed.high)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    items: dict[str, OccurrenceId] = {}
    for name, plant, origin in (
        ("cactus_chore", cactus, TaskOrigin.recurrence),
        ("cactus_extra", cactus, TaskOrigin.decision),
        ("fern_chore", fern, TaskOrigin.recurrence),
    ):
        items[name] = await nw.occurrence(
            plant,
            TaskKind.humidity_care,
            due=first,
            earliest=first - DAY,
            latest=first,
            origin=origin,
        )
    await only(nw, water, *items.values())
    for plant in (cactus, fern):
        await hold_other_chores(nw, plant, {TaskKind.humidity_care})
    for n in range(5):  # a chore ignored three times would lapse and ask on day 3
        await day_of_messages(nw, first + n * DAY)
    states = {name: (await nw.w.tasks.get(i)).state for name, i in items.items()}
    assert states["cactus_chore"] is TaskState.superseded
    assert states["cactus_extra"] is TaskState.superseded
    assert (await nw.w.tasks.get(items["cactus_chore"])).resolved_by is None  # the system
    cadences = Cadences(
        nw.w.container
    )  # the high-need plant's chore lapsed and asked; the other never did
    assert await cadences.asked(fern, TaskKind.humidity_care)
    assert not await cadences.asked(cactus, TaskKind.humidity_care)
    assert (cactus, TaskKind.humidity_care) not in await cadences.pending()


# -- 3: a question nobody answered is asked again ---------------------------------------------------


async def _reask_world(nw: NudgeWorld) -> tuple[PlantId, date]:
    driver = await past_calibration(nw.w, sensitivity=None, status=PlantStatus.stressed)
    gardener = await past_calibration(nw.w, sensitivity=AVG)
    nw.quiet_decisions()
    await nw.settle()
    first = nw.w.today
    water = await nw.occurrence(driver, TaskKind.water, latest=first)
    rotate = await nw.occurrence(
        gardener,
        TaskKind.rotate,
        due=first,
        earliest=first - DAY,
        latest=first,
        origin=TaskOrigin.recurrence,
    )
    await only(nw, water, rotate)
    await hold_other_chores(nw, gardener, {TaskKind.rotate})
    return gardener, first


async def _asked_days(nw: NudgeWorld, gardener: PlantId, first: date, days: range) -> list[int]:
    out = []
    for n in days:
        content = await day_of_messages(nw, first + n * DAY)
        assert content is not None
        if any(
            q.plant_id == gardener and q.kind is TaskKind.rotate for q in content.cadence_questions
        ):
            out.append(n)
    return out


async def test_a_question_delivered_and_never_answered_is_asked_again_at_the_next_lapse(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    gardener, first = await _reask_world(nw)
    # lapsed on day 3 and asked; re-dated 14 days on, due on day 17, ignored on 17, 18 and 19: asked again on 20
    assert await _asked_days(nw, gardener, first, range(0, 24)) == [3, 20]
    cadences = Cadences(nw.w.container)
    assert await cadences.asked(gardener, TaskKind.rotate)
    assert not await cadences.chosen(gardener, TaskKind.rotate)


@pytest.mark.parametrize(
    "cadence", [ChoreCadence.normal, ChoreCadence.half], ids=["keep", "half as often"]
)
async def test_an_answer_stops_any_re_ask(nudge_world: NudgeWorld, cadence: ChoreCadence) -> None:
    nw = nudge_world
    gardener, first = await _reask_world(nw)
    assert await _asked_days(nw, gardener, first, range(0, 5)) == [3]
    await nw.w.engine.set_chore_cadence(nw.w.admin, gardener, TaskKind.rotate, cadence)
    assert await Cadences(nw.w.container).chosen(gardener, TaskKind.rotate)
    assert await _asked_days(nw, gardener, first, range(5, 40)) == []  # it lapsed again, silently


async def test_a_change_on_the_chores_screen_answers_the_question_too(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    gardener, first = await _reask_world(nw)
    assert await _asked_days(nw, gardener, first, range(0, 5)) == [3]
    admin = nw.w.admin  # stop, then set back to normal on the Chores screen
    await nw.w.engine.set_chore_cadence(admin, gardener, TaskKind.rotate, ChoreCadence.stopped)
    await nw.w.engine.set_chore_cadence(admin, gardener, TaskKind.rotate, ChoreCadence.normal)
    assert await _asked_days(nw, gardener, first, range(5, 40)) == []


async def test_an_answer_through_an_old_message_clears_a_waiting_re_ask(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    gardener, first = await _reask_world(nw)
    assert await _asked_days(nw, gardener, first, range(0, 21)) == [3, 20]
    cadences = Cadences(nw.w.container)
    assert (
        gardener,
        TaskKind.rotate,
    ) in await cadences.pending()  # delivered, waiting for the next planning
    # a member taps Keep on the day 3 message, still on the screen
    await nw.w.engine.set_chore_cadence(nw.w.admin, gardener, TaskKind.rotate, ChoreCadence.normal)
    assert await cadences.pending() == {}
    assert await _asked_days(nw, gardener, first, range(21, 24)) == []


async def test_legacy_state_asked_without_a_choice_asks_once_more_at_the_next_lapse(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    gardener, first = await _reask_world(nw)
    await Cadences(nw.w.container).mark_asked(
        gardener, TaskKind.rotate
    )  # the state before this rule
    assert await _asked_days(nw, gardener, first, range(0, 24)) == [3, 20]
