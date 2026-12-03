"""Acceptance 16: register() binds Weather, subscribes to the two events, adds both jobs, and calls
weather.pipeline.register only when that sub-package exists."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from typing import Any, cast

import pytest

import plantnurse.weather as weather
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Container, EveryTick, Interval, JobRegistry
from plantnurse.domain.events import LocationChangedEvent, PlacementChangedEvent
from plantnurse.domain.ids import PlacementId, PlantId, RoomId
from plantnurse.domain.light_weather import SyncResult, Weather
from plantnurse.state import StateHandle
from plantnurse.weather.service import WeatherService
from tests.weather.conftest import World


class RecordingBus:
    def __init__(self) -> None:
        self.subscriptions: list[tuple[type, str, Callable[..., Awaitable[None]]]] = []

    def subscribe(
        self, event_type: type, name: str, handler: Callable[..., Awaitable[None]]
    ) -> None:
        self.subscriptions.append((event_type, name, handler))


class FakeContainer:
    """Just enough of the Container for register(): provide, jobs, events, state, hooks."""

    def __init__(self, clock: ManualClock) -> None:
        self.provided: dict[type, object] = {}
        self.jobs = JobRegistry()
        self.events = RecordingBus()
        self.clock = clock
        self.db = object()
        self.shutdown: list[Callable[[], Awaitable[None]]] = []

    def provide(self, protocol: type, impl: object, *, replace: bool = False) -> None:
        if protocol in self.provided and not replace:
            raise ValueError("already provided")
        self.provided[protocol] = impl

    def get(self, protocol: type) -> object:
        return self.provided[protocol]

    def state_for(self, package: str) -> StateHandle:
        return StateHandle(package, cast(Any, self.db), self.clock)

    def on_shutdown(self, hook: Callable[[], Awaitable[None]]) -> None:
        self.shutdown.append(hook)


def hide_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name, *a: None if name == weather.PIPELINE else real(name, *a),
    )


async def test_register_binds_weather_subscribes_to_both_events_and_adds_both_jobs(
    manual_clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_pipeline(monkeypatch)
    container = FakeContainer(manual_clock)
    weather.register(cast(Container, container))
    service = container.provided[Weather]
    assert isinstance(service, WeatherService)
    assert container.provided[WeatherService] is service
    assert {(t, n) for t, n, _ in container.events.subscriptions} == {
        (LocationChangedEvent, "weather.location_changed"),
        (PlacementChangedEvent, "weather.placement_changed"),
    }
    handlers = {n: h for _, n, h in container.events.subscriptions}
    assert handlers["weather.location_changed"] == service.on_location_changed
    assert handlers["weather.placement_changed"] == service.on_placement_changed
    jobs = {j.name: j for j in container.jobs.list()}
    assert set(jobs) == {"weather.sync", "weather.archive"}
    assert jobs["weather.sync"].schedule == Interval(10800)
    assert jobs["weather.archive"].schedule == EveryTick()
    assert jobs["weather.sync"].after == jobs["weather.archive"].after == ()
    assert len(container.shutdown) == 1
    await container.shutdown[0]()


async def test_the_jobs_run_the_service(
    manual_clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_pipeline(monkeypatch)
    calls: list[str] = []

    async def sync(self: WeatherService, *, force: bool = False) -> SyncResult:
        calls.append("sync")
        return SyncResult(location_id=None, requested=False, hours_written=0, synced_at=None)

    async def archive(self: WeatherService) -> None:
        calls.append("archive")

    monkeypatch.setattr(WeatherService, "sync", sync)
    monkeypatch.setattr(WeatherService, "archive_job", archive)
    container = FakeContainer(manual_clock)
    weather.register(cast(Container, container))
    now = manual_clock.now()
    await container.jobs.get("weather.sync").fn(now)
    await container.jobs.get("weather.archive").fn(now)
    assert calls == ["sync", "archive"]
    await container.shutdown[0]()


async def test_without_a_pipeline_register_does_nothing_more(
    manual_clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_pipeline(monkeypatch)
    sys.modules.pop(weather.PIPELINE, None)
    container = FakeContainer(manual_clock)
    weather.register(cast(Container, container))
    assert weather.PIPELINE not in sys.modules
    assert set(container.provided) == {Weather, WeatherService}  # Light is T27's to provide
    await container.shutdown[0]()


async def test_with_a_pipeline_stub_its_register_is_called_once_with_the_container(
    manual_clock: ManualClock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg = tmp_path / "pipeline"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        "calls = []\n\ndef register(container):\n    calls.append(container)\n"
    )
    # Stub folder first, so it wins whether or not a real weather.pipeline exists; the real module
    # and the package attribute are set aside (monkeypatch restores both) while the stub runs.
    monkeypatch.setattr(weather, "__path__", [str(tmp_path), *weather.__path__])
    monkeypatch.delitem(sys.modules, weather.PIPELINE, raising=False)
    monkeypatch.delattr(weather, "pipeline", raising=False)
    importlib.invalidate_caches()
    container = FakeContainer(manual_clock)
    try:
        weather.register(cast(Container, container))
        stub = sys.modules[weather.PIPELINE]
        assert Path(stub.__file__ or "").parent == pkg  # the stub, not a real pipeline
        assert stub.calls == [container]
        assert Weather in container.provided  # Weather is bound before the pipeline runs
        await container.shutdown[0]()
    finally:
        sys.modules.pop(weather.PIPELINE, None)
        if hasattr(weather, "pipeline"):
            delattr(weather, "pipeline")
        monkeypatch.undo()  # puts back the real module and attribute, if there were any
        importlib.invalidate_caches()


async def test_sync_now_is_the_weather_sync(manual_clock: ManualClock) -> None:
    class Recorder:
        forced: list[bool] = []

        async def sync(self, *, force: bool = False) -> SyncResult:
            self.forced.append(force)
            return SyncResult(location_id=None, requested=False, hours_written=0, synced_at=None)

    container = FakeContainer(manual_clock)
    container.provide(Weather, Recorder())
    result = await weather.sync_now(cast(Container, container))
    assert result.requested is False and Recorder.forced == [False]


async def test_build_app_registers_the_package_for_real(
    migrated_db: Settings, manual_clock: ManualClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    hide_pipeline(monkeypatch)
    app = build_app(migrated_db, manual_clock, None, None, packages=["plantnurse.weather"])
    try:
        assert isinstance(app.container.get(Weather), WeatherService)
        names = {j.name for j in app.container.jobs.list()}
        assert {"weather.sync", "weather.archive"} <= names
        assert {"weather.location_changed", "weather.placement_changed"} <= set(
            app.container.events.subscribers()
        )
    finally:
        await app.stop()


# --- the placement handler -------------------------------------------------------------------


def placement_event(world: World, *, outdoor: bool) -> PlacementChangedEvent:
    return PlacementChangedEvent(
        plant_id=PlantId(1),
        placement_id=PlacementId(1),
        room_id=RoomId(1),
        previous_room_id=RoomId(1),
        outdoor=outdoor,
        effective_from=world.clock.now(),
        resolved_occurrence_ids=(),
        occurred_at=world.clock.now(),
    )


async def test_an_outdoor_placement_syncs_unless_the_forecast_is_fresh_an_indoor_one_never(
    world: World,
) -> None:
    await world.set_location()
    await world.service.on_placement_changed(placement_event(world, outdoor=False))
    assert world.om.requests == []
    await world.service.on_placement_changed(placement_event(world, outdoor=True))
    assert len(world.om.requests) == 1
    await world.service.on_placement_changed(placement_event(world, outdoor=True))  # a repeat
    assert len(world.om.requests) == 1
    world.clock.advance(timedelta(hours=3))
    await world.service.on_placement_changed(placement_event(world, outdoor=True))
    assert len(world.om.requests) == 2


async def test_an_outdoor_placement_while_the_service_is_down_does_not_fail_the_handler(
    world: World,
) -> None:
    await world.set_location()
    world.om.forecast_status = 503
    await world.service.on_placement_changed(placement_event(world, outdoor=True))  # logged only
