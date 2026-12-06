"""Acceptance 9 and 11a: candidate spots, one vectorised call, the job lifecycle, and the time."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from plantnurse.domain.enums import (
    Compass8,
    HeatmapSpotKind,
    HeatmapState,
    Wall,
)
from plantnurse.domain.ids import RoomId
from plantnurse.domain.light_weather import (
    HeatmapComputing,
    HeatmapNotAvailable,
    HeatmapReady,
    HeatmapResult,
    RoomFrame,
    WindowFrame,
)
from plantnurse.weather.pipeline import heatmaps, store
from tests.weather.pipeline.conftest import Counts
from tests.weather.pipeline.support import Lab, utc

SMALL = RoomFrame(width_m=2.0, depth_m=2.0, height_m=2.5, rotation_deg=0.0)
SMALL_WINDOW = WindowFrame(wall=Wall.C, offset_m=0.5, width_m=1.0, height_m=1.2, sill_m=0.8)
BIG = RoomFrame(width_m=4.0, depth_m=5.0, height_m=2.6, rotation_deg=20.0)
BIG_WINDOWS = [
    WindowFrame(wall=Wall.C, offset_m=0.6, width_m=1.6, height_m=1.5, sill_m=0.8),
    WindowFrame(wall=Wall.B, offset_m=1.5, width_m=1.2, height_m=1.4, sill_m=0.9),
]


async def drain(lab: Lab) -> list[RoomId]:
    done = []
    while (room := await lab.svc.process_heatmap_queue()) is not None:
        done.append(room)
    return done


async def jobs(lab: Lab, room_id: RoomId) -> list[store.Job]:
    async with lab.w.db.session() as session:
        return await store.jobs_of(session, room_id)


async def result_of(lab: Lab, room_id: RoomId) -> HeatmapResult:
    view = await lab.svc.heatmap(room_id)
    assert isinstance(view, HeatmapReady)
    return view.result


def expected_2x2() -> list[tuple[HeatmapSpotKind, float, float, float]]:
    """The candidate rule written out by hand for the 2 x 2 m room: window 0.5..1.5 m on the south
    wall, sill 0.8 m; one plant at (1.0, 1.4)."""
    spots: list[tuple[HeatmapSpotKind, float, float, float]] = []
    for u in (0.625, 0.875, 1.125, 1.375):  # four sill spots, a quarter metre apart, 0.15 m in
        spots.append((HeatmapSpotKind.sill, u, 0.15, 1.0))
    centres = [0.125 + 0.25 * k for k in range(8)]  # grid cell centres of a 2 m side
    for x in centres:
        for y in centres:
            if min(x, 2 - x, y, 2 - y) <= 0.75:  # not the four central cells (0.875, 1.125)
                spots += [(HeatmapSpotKind.wall_band, x, y, h) for h in (0.3, 0.8, 1.2)]
    spots += [(HeatmapSpotKind.plant, 1.0, 1.4, h) for h in (0.3, 0.8, 1.2)]
    return spots


async def test_the_candidate_rule_gives_exactly_the_expected_spots(
    lab: Lab, counts: Counts
) -> None:
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW])
    plant = await lab.plant(room, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    assert await drain(lab) == [room.id]
    result = await result_of(lab, room.id)
    got = [(s.kind, s.x_m, s.y_m, s.height_m) for s in result.spots]
    want = expected_2x2()
    assert len(want) == 4 + 60 * 3 + 3
    assert len(got) == len(want)
    for have, expect in zip(got, want, strict=True):
        assert have[0] is expect[0]
        assert have[1:] == pytest.approx(expect[1:])
    assert result.heights_m == (0.3, 0.8, 1.2) and result.grid_m == 0.25
    window = (await lab.inv.room(room.id)).windows[0]
    for s in result.spots:
        assert s.window_id == window.id and s.window_facing is Compass8.s
        assert s.window_distance_m == pytest.approx(s.y_m)  # distance to the south wall
        assert (s.plant_id == plant.id) is (s.kind is HeatmapSpotKind.plant)
        assert [m.month for m in s.months] == list(range(1, 13))
    assert counts.evaluate == 1  # all spots, all twelve months: one call


async def test_a_read_during_computation_is_the_previous_result_marked_computing(
    lab: Lab, counts: Counts, monkeypatch: pytest.MonkeyPatch
) -> None:
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW])
    plant = await lab.plant(room, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    await drain(lab)
    first = await result_of(lab, room.id)

    started, release = threading.Event(), threading.Event()
    original: Callable[..., Any] = heatmaps.compute_result

    def blocked(*args: Any, **kwargs: Any) -> Any:
        started.set()
        assert release.wait(30)
        return original(*args, **kwargs)

    await lab.move(plant.id, 0.5, 0.5, 0.8)  # a new key: the job queues
    monkeypatch.setattr(heatmaps, "compute_result", blocked)
    run = asyncio.create_task(lab.svc.process_heatmap_queue())
    assert await asyncio.to_thread(started.wait, 30)

    view = await lab.svc.heatmap(room.id)  # a read while the job runs
    assert isinstance(view, HeatmapComputing) and view.previous == first
    # two triggers during the run queue one rerun, not two
    await lab.move(plant.id, 0.6, 0.6, 0.8)
    await lab.move(plant.id, 0.7, 0.7, 0.8)
    running = [j for j in await jobs(lab, room.id) if j.state is HeatmapState.running]
    assert len(running) == 1 and running[0].rerun_queued is True
    assert [j for j in await jobs(lab, room.id) if j.state is HeatmapState.queued] == []

    release.set()
    assert await run == room.id
    queued = [j for j in await jobs(lab, room.id) if j.state is HeatmapState.queued]
    assert len(queued) == 1  # the single rerun, for the newest key
    monkeypatch.setattr(heatmaps, "compute_result", original)
    assert await drain(lab) == [room.id]
    latest = await result_of(lab, room.id)
    assert latest.key != first.key
    plant_spot = next(s for s in latest.spots if s.kind is HeatmapSpotKind.plant)
    assert (plant_spot.x_m, plant_spot.y_m) == pytest.approx((0.7, 0.7))
    assert counts.evaluate == 3  # the first result, the run, the rerun


async def test_a_failed_run_keeps_the_rerun_that_was_queued_during_it(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW])
    plant = await lab.plant(room, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    started, release = threading.Event(), threading.Event()
    original: Callable[..., Any] = heatmaps.compute_result

    def fails_when_released(*args: Any, **kwargs: Any) -> Any:
        started.set()
        assert release.wait(30)
        raise ValueError("boom")

    monkeypatch.setattr(heatmaps, "compute_result", fails_when_released)
    run = asyncio.create_task(lab.svc.process_heatmap_queue())
    assert await asyncio.to_thread(started.wait, 30)
    await lab.move(plant.id, 0.5, 0.5, 0.8)  # a trigger while the job runs
    await lab.move(plant.id, 0.6, 0.6, 0.8)  # and another: still one rerun
    release.set()
    assert await run is None  # the run failed

    states = sorted(j.state.value for j in await jobs(lab, room.id))
    assert states == ["failed", "queued"]  # exactly one queued rerun survives the failure
    monkeypatch.setattr(heatmaps, "compute_result", original)
    assert await drain(lab) == [room.id]
    view = await lab.svc.heatmap(room.id)
    assert isinstance(view, HeatmapReady)
    spot = next(s for s in view.result.spots if s.kind is HeatmapSpotKind.plant)
    assert (spot.x_m, spot.y_m) == pytest.approx((0.6, 0.6))  # the rerun is for the newest position


async def test_a_read_with_no_result_says_computing_without_a_previous_or_not_available(
    lab: Lab,
) -> None:
    await lab.location()
    room = await lab.room(SMALL, [SMALL_WINDOW], deliver=False)
    assert isinstance(await lab.svc.heatmap(room.id), HeatmapNotAvailable)
    await lab.svc.request_heatmap(room.id)
    view = await lab.svc.heatmap(room.id)
    assert isinstance(view, HeatmapComputing) and view.previous is None


async def test_request_queues_one_job_only_when_there_is_no_current_result(lab: Lab) -> None:
    """Acceptance 11a."""
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW], deliver=False)  # no event: nothing is queued yet
    assert await jobs(lab, room.id) == []
    assert await lab.svc.request_heatmap(room.id) is True
    assert await lab.svc.request_heatmap(room.id) is False
    assert len(await jobs(lab, room.id)) == 1
    assert await drain(lab) == [room.id]
    before = await jobs(lab, room.id)
    assert await lab.svc.request_heatmap(room.id) is False  # a current result exists
    assert await jobs(lab, room.id) == before


async def test_a_failed_job_is_marked_and_the_queue_goes_on(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    await lab.location()
    await lab.weather_ready()
    broken = await lab.room(SMALL, [SMALL_WINDOW], deliver=False)
    fine = await lab.room(SMALL, [SMALL_WINDOW], deliver=False, name="Second")
    original: Callable[..., Any] = heatmaps.compute_result
    calls: list[RoomId] = []

    def flaky(room_id: RoomId, *args: Any, **kwargs: Any) -> Any:
        calls.append(room_id)
        if room_id == broken.id:
            raise ValueError("boom")
        return original(room_id, *args, **kwargs)

    monkeypatch.setattr(heatmaps, "compute_result", flaky)
    await lab.svc.request_heatmap(broken.id)
    await lab.svc.request_heatmap(fine.id)
    assert await lab.svc.process_heatmap_queue() is None  # the first (broken) run fails
    assert [j.state for j in await jobs(lab, broken.id)] == [HeatmapState.failed]
    assert await lab.svc.process_heatmap_queue() == fine.id
    assert isinstance(await lab.svc.heatmap(fine.id), HeatmapReady)
    assert calls == [broken.id, fine.id]


async def test_a_job_left_running_by_a_dead_process_is_queued_again_at_start(lab: Lab) -> None:
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW], deliver=False)
    await lab.svc.request_heatmap(room.id)
    async with lab.w.db.transaction() as session:
        (row,) = await store.heatmap_rows(session, room.id)
        row.state = HeatmapState.running
    assert await drain(lab) == [room.id]
    assert [j.state for j in await jobs(lab, room.id)] == [HeatmapState.complete]


@pytest.mark.timing
async def test_a_two_window_room_with_three_years_of_weather_takes_under_five_seconds(
    lab: Lab, counts: Counts
) -> None:
    """Acceptance 9: archive stored, caches cold: request, compute, read, end to end."""
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(BIG, BIG_WINDOWS, deliver=False)
    for x, y in ((1.0, 1.0), (3.0, 2.0), (2.0, 4.0)):
        await lab.plant(room, x, y, 0.8, since=utc(2026, 11, 1), deliver=False)
    started = time.perf_counter()
    assert await lab.svc.request_heatmap(room.id) is True
    assert await drain(lab) == [room.id]
    result = await result_of(lab, room.id)
    elapsed = time.perf_counter() - started
    print(f"heatmap end to end: {elapsed:.2f} s for {len(result.spots)} spots")
    assert len(result.spots) > 500 and counts.evaluate == 1
    assert elapsed < 5.0


async def test_old_complete_rows_are_pruned_but_the_stale_fallback_stays(lab: Lab) -> None:
    """QA L1 bug 3 (rule 16): a completed job keeps itself and the newest earlier complete row only."""
    await lab.location()
    await lab.weather_ready()
    room = await lab.room(SMALL, [SMALL_WINDOW])
    plant = await lab.plant(room, 1.0, 1.4, 0.8, since=utc(2026, 11, 1))
    await drain(lab)
    for i in range(5):
        await lab.move(plant.id, 0.5 + 0.1 * i, 0.5, 0.8)
        await drain(lab)
        complete = [r for r in await jobs(lab, room.id) if r.state is HeatmapState.complete]
        assert len(complete) <= 2
    latest = await result_of(lab, room.id)
    assert len([r for r in await jobs(lab, room.id) if r.state is HeatmapState.complete]) == 2
    await lab.move(plant.id, 1.5, 0.5, 0.8)  # a new key is queued; the previous result still serves
    view = await lab.svc.heatmap(room.id)
    assert isinstance(view, HeatmapComputing) and view.previous == latest
