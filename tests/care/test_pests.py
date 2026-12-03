"""Pest protocols, neighbour inspections and the pest watch of a new plant (section 7)."""

from __future__ import annotations

from datetime import datetime

from plantnurse.domain.enums import (
    CareKind,
    CheckResult,
    HeightPreset,
    IssueKey,
    PestPhase,
    PestType,
    ProtocolKind,
    ProtocolState,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    UrgentAlertKind,
)
from plantnurse.domain.ids import OccurrenceId, PlantId, RoomId
from plantnurse.domain.services import CareInput, CompletionInput, Occurrence
from tests.care.conftest import DAY, CareWorld

K = TaskKind


async def open_of(w: CareWorld, pid: PlantId, kind: TaskKind) -> list[Occurrence]:
    """Open occurrences of the kind that this package made (the engine plans its own pest checks too)."""
    await w.drain()
    return sorted(
        (
            o
            for o in await w.tasks.open_for_plant(pid)
            if o.kind is kind and o.origin is TaskOrigin.pest_protocol
        ),
        key=lambda o: o.id,
    )


async def finish(
    w: CareWorld,
    occ: Occurrence | OccurrenceId,
    response: TaskResponse,
    happened_at: datetime | None = None,
) -> None:
    """Complete an occurrence now (the clock stands on the day it is done)."""
    oid = occ if isinstance(occ, int) else occ.id
    await w.tasks.complete(
        w.admin,
        oid,
        0,
        CompletionInput(response=response, happened_at=happened_at),
        operation_id=f"done-{oid}-{w._n}",
    )
    w._n += 1
    await w.drain()


async def infect(w: CareWorld, pid: PlantId, pest: PestType) -> None:
    await w.diagnose(pid, issue_key=IssueKey.pests, pest_type=pest)
    await w.drain()


async def put(
    w: CareWorld, pid: PlantId, room: RoomId, x: float, y: float, shelf: bool = False
) -> None:
    await w.place(pid, room, x, y, preset=HeightPreset.shelf if shelf else HeightPreset.table)


async def run_rounds(w: CareWorld, pid: PlantId, rounds: int, gap: int) -> None:
    """Do every treatment round on the day it is due; each next one is due gap days after the previous."""
    for n in range(rounds):
        (round_,) = await open_of(w, pid, K.pest_treatment)
        assert round_.due_on == w.today, n
        await finish(w, round_, TaskResponse.done)
        if n < rounds - 1:
            (nxt,) = await open_of(w, pid, K.pest_treatment)
            assert nxt.due_on == w.today + gap * DAY and nxt.latest_on == nxt.due_on + DAY
            w.advance(days=gap)


async def test_spider_mites_isolate_three_rounds_and_inspect_exactly_the_neighbours(
    world: CareWorld,
) -> None:
    w = world
    room, other = await w.room(), await w.room(airing=False)
    sick, near, near09, mate, far_mate, was_near, old_near, table = [
        await w.plant() for _ in range(8)
    ]
    await put(w, sick, room, 1.0, 1.0, shelf=True)
    await put(w, near, room, 1.5, 1.0)  # 0.5 m
    await put(w, near09, room, 1.9, 1.0)  # 0.9 m
    await put(w, mate, room, 2.5, 1.0, shelf=True)  # 1.5 m, on the same shelf height
    await put(w, far_mate, room, 3.5, 1.0, shelf=True)  # 2.5 m: beyond the shelf
    await put(w, table, room, 2.5, 1.0)  # 1.5 m but not on the shelf
    await put(w, was_near, room, 1.3, 1.0)
    await put(w, old_near, room, 1.3, 1.2)
    w.advance(days=2)
    await put(w, old_near, other, 1.0, 1.0)  # stood beside it 20 days before the finding
    w.advance(days=10)
    await put(w, was_near, other, 1.0, 1.0)  # stood beside it 10 days before the finding
    w.advance(days=10)
    await infect(w, sick, PestType.spider_mites)

    view = await w.advisor.active_pest_protocol(sick)
    assert view is not None and view.pest_type is PestType.spider_mites
    assert (view.phase, view.rounds_total, view.rounds_done) is not None
    assert (view.phase, view.rounds_total, view.rounds_done) == (PestPhase.rounds, 3, 0)
    assert view.key == "pest.spider_mites" and view.next_due_on == w.today
    assert len(await open_of(w, sick, K.isolate)) == 1
    inspected = {
        p
        for p in (near, near09, mate, far_mate, was_near, old_near, table)
        if await open_of(w, p, K.pest_inspection)
    }
    assert inspected == {near, near09, mate, was_near}
    await infect(w, sick, PestType.spider_mites)  # a repeat of the same finding starts nothing new
    assert len(await w.advisor.store.protocols(plant_id=sick, kind=ProtocolKind.pest)) == 1
    assert len(await open_of(w, near, K.pest_inspection)) == 1

    await run_rounds(w, sick, 3, 5)
    done = await w.advisor.active_pest_protocol(sick)
    assert done is not None and done.phase is PestPhase.inspections and done.rounds_done == 3
    finished_on = w.today
    clean = await open_of(w, sick, K.pest_inspection)
    assert [o.due_on for o in clean] == [finished_on + 7 * DAY, finished_on + 21 * DAY]


async def test_two_clean_inspections_end_the_protocol(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await infect(w, pid, PestType.mealybug)
    await run_rounds(w, pid, 4, 7)
    first, second = await open_of(w, pid, K.pest_inspection)
    w.advance(days=7)
    await finish(w, first, TaskResponse.nothing_found)
    one = await w.advisor.active_pest_protocol(pid)
    assert one is not None and one.clean_inspections == 1
    w.advance(days=14)
    await finish(w, second, TaskResponse.nothing_found)
    assert await w.advisor.active_pest_protocol(pid) is None
    (stored,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest)
    assert stored.state is ProtocolState.completed


async def test_a_finding_at_the_first_inspection_restarts_the_rounds(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await infect(w, pid, PestType.spider_mites)
    await run_rounds(w, pid, 3, 5)
    first, second = await open_of(w, pid, K.pest_inspection)
    w.advance(days=7)
    await finish(w, first, TaskResponse.found_something)
    assert (await w.tasks.get(second.id)).state is TaskState.superseded
    view = await w.advisor.active_pest_protocol(pid)
    assert view is not None and (view.phase, view.rounds_done, view.clean_inspections) == (
        PestPhase.rounds,
        0,
        0,
    )
    (again,) = await open_of(w, pid, K.pest_treatment)
    assert again.due_on == w.today
    await run_rounds(w, pid, 3, 5)  # the same series once more
    assert len(await open_of(w, pid, K.pest_inspection)) == 2


async def test_fungus_gnats_get_traps_and_no_rounds(world: CareWorld) -> None:
    w = world
    pid = await w.plant()
    await infect(w, pid, PestType.fungus_gnats)
    view = await w.advisor.active_pest_protocol(pid)
    assert view is not None and (view.phase, view.rounds_total) == (PestPhase.traps, 0)
    assert "traps" in view.text
    assert len(await open_of(w, pid, K.set_traps)) == 1
    assert await open_of(w, pid, K.pest_treatment) == []
    (traps,) = await open_of(w, pid, K.set_traps)
    await finish(w, traps, TaskResponse.done)
    assert await open_of(w, pid, K.pest_treatment) == []
    assert len(await open_of(w, pid, K.pest_inspection)) == 2


async def test_a_neighbour_finding_starts_its_protocol_and_raises_one_urgent_alert(
    world: CareWorld,
) -> None:
    w = world
    room = await w.room()
    sick, near = await w.plant(), await w.plant()
    await put(w, sick, room, 1.0, 1.0)
    await put(w, near, room, 1.4, 1.0)
    await infect(w, sick, PestType.thrips)
    (inspection,) = await open_of(w, near, K.pest_inspection)
    assert (inspection.payload or {})["source_plant_id"] == sick
    await finish(w, inspection, TaskResponse.found_something)
    view = await w.advisor.active_pest_protocol(near)
    assert view is not None and view.pest_type is PestType.thrips and view.rounds_total == 4
    assert list(w.alerts.raised) == [f"pests_nearby:{near}:{sick}"]
    kind, plants, _ = w.alerts.raised[f"pests_nearby:{near}:{sick}"]
    assert kind is UrgentAlertKind.pests_nearby and plants == (near, sick)
    await w.drain()
    assert w.alerts.calls == 1  # nothing raised twice
    assert len(await open_of(w, near, K.isolate)) == 1


async def test_the_back_dated_round_sets_the_next_one_from_when_it_happened(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant()
    await infect(w, pid, PestType.spider_mites)
    (first,) = await open_of(w, pid, K.pest_treatment)
    await finish(w, first, TaskResponse.done, happened_at=w.clock.now() - 2 * DAY)
    (second,) = await open_of(w, pid, K.pest_treatment)
    assert (
        second.due_on == w.today + 3 * DAY
    )  # 5 days after the day it was done, not after the day it was told


async def watch_checks(w: CareWorld, pid: PlantId) -> list[Occurrence]:
    return await open_of(w, pid, K.pest_check)


async def test_a_plant_new_to_the_home_gets_the_first_inspection_and_the_second_once_it_is_answered(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today)
    (first,) = await watch_checks(w, pid)
    assert first.due_on == w.today + 7 * DAY
    assert {r.kind.value for r in await w.advisor.evaluate_risks(pid)} == {"new_to_home"}
    assert [o.id for o in await watch_checks(w, pid)] == [first.id]  # asking again adds nothing
    w.advance(days=7)
    await finish(w, first, TaskResponse.nothing_found)
    (second,) = await watch_checks(w, pid)
    assert second.due_on == w.today + 7 * DAY and second.id != first.id
    w.advance(days=7)
    await finish(w, second, TaskResponse.nothing_found)
    assert await watch_checks(w, pid) == []
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.completed
    assert await w.advisor.active_pest_protocol(pid) is None


async def test_a_finding_in_the_pest_watch_starts_a_pest_protocol_and_leaves_no_second_check(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today)
    (first,) = await watch_checks(w, pid)
    w.advance(days=7)
    await finish(w, first, TaskResponse.found_something)
    assert await watch_checks(w, pid) == []
    view = await w.advisor.active_pest_protocol(pid)
    assert view is not None and view.pest_type is PestType.other and view.rounds_total == 3
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.completed and set(watch.data["occ"]) == {"1"}


async def test_a_neighbour_inspection_that_resolves_a_watch_check_advances_the_watch(
    world: CareWorld,
) -> None:
    w = world
    room = await w.room()
    sick, newcomer = await w.plant(), await w.plant(new_to_home_on=w.today)
    await put(w, sick, room, 1.0, 1.0)
    await put(w, newcomer, room, 1.4, 1.0)
    (first,) = await watch_checks(w, newcomer)
    await infect(w, sick, PestType.mealybug)
    (inspection,) = await open_of(w, newcomer, K.pest_inspection)
    w.advance(days=3)
    await finish(w, inspection, TaskResponse.nothing_found)
    assert (await w.tasks.get(first.id)).state is TaskState.done  # Tasks resolved it, silently
    (second,) = await watch_checks(w, newcomer)  # and the watch moved on
    assert second.id != first.id and second.due_on == w.today + 11 * DAY
    w.advance(days=8)
    await finish(w, second, TaskResponse.nothing_found)
    (watch,) = await w.advisor.store.protocols(plant_id=newcomer, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.completed


async def test_logged_care_that_resolves_a_watch_check_is_read_from_care_logged(
    world: CareWorld,
) -> None:
    w = world
    quiet, bugged = await w.plant(new_to_home_on=w.today), await w.plant(new_to_home_on=w.today)
    (quiet_first,) = await watch_checks(w, quiet)
    (bugged_first,) = await watch_checks(w, bugged)
    w.advance(days=7)
    for pid, result in ((quiet, CheckResult.nothing_found), (bugged, CheckResult.found_something)):
        await w.care.log_care(
            w.admin, pid, CareInput(kind=CareKind.pest_check, check_result=result)
        )
    await w.drain()
    assert (await w.tasks.get(quiet_first.id)).state is TaskState.done
    assert (await w.tasks.get(bugged_first.id)).state is TaskState.done
    assert len(await watch_checks(w, quiet)) == 1  # the second inspection, now
    assert await watch_checks(w, bugged) == []
    view = await w.advisor.active_pest_protocol(bugged)
    assert view is not None and view.pest_type is PestType.other
    assert await w.advisor.active_pest_protocol(quiet) is None


async def test_a_plant_added_long_after_arrival_has_no_watch(world: CareWorld) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today - 30 * DAY)
    assert await watch_checks(w, pid) == []
