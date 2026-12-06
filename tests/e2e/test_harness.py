"""Self-tests of the end-to-end harness (T42): switches, time, restart, Mini App signing, logs, traffic."""

from __future__ import annotations

import asyncio
import importlib
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock_time
from pathlib import Path
from typing import Any

import httpx
import pytest
from respx.models import AllMockedAssertionError
from sqlalchemy import select

import plantnurse.app as app_module
import tests.e2e.harness as harness_module
from plantnurse.container import Daily
from plantnurse.db.models.core import OutboxDeliveryRow, OutboxRow
from plantnurse.db.models.engine import JobRunRow
from plantnurse.db.models.weather import SunPositionRow
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import (
    Chat,
    DecisionAdvisor,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    SpeciesKnowledge,
)
from plantnurse.domain.ai import Router as PlantRouter
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import CareKind, PhotoSource, TaskKind, TaskOrigin, TaskResponse
from plantnurse.domain.ids import OperationId, PlantId
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.render import Render
from plantnurse.domain.services import CareInput, CompletionInput, NewOccurrence
from tests.e2e.harness import (
    HOUSEHOLD_ZONE,
    SWITCHES,
    Harness,
    HarnessError,
    resolve_switches,
    sign_init_data,
    start_harness,
)
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import identify_output
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import BOT_TOKEN

Factory = Callable[..., AbstractAsyncContextManager[Harness]]
ALL_FAKE = {name: "fake" for name in SWITCHES}


# --- switches ------------------------------------------------------------------------------------


def test_every_switch_is_real_when_every_package_is_merged() -> None:
    assert resolve_switches() == {name: "real" for name in SWITCHES}


def test_a_switch_can_be_forced_to_fake() -> None:
    switches = resolve_switches({"care": "fake", "ai": "fake"})
    assert switches["care"] == "fake" and switches["ai"] == "fake" and switches["weather"] == "real"


def test_forcing_real_on_an_unmerged_package_fails_naming_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        app_module, "PACKAGES", [p for p in app_module.PACKAGES if p != "plantnurse.care"]
    )
    assert resolve_switches()["care"] == "fake"  # not merged: fake by default
    with pytest.raises(HarnessError, match=r"plantnurse\.care"):
        resolve_switches({"care": "real"})
    assert resolve_switches({"care": "fake"})["care"] == "fake"


def test_an_unknown_switch_is_refused() -> None:
    with pytest.raises(HarnessError, match="no switch named 'chat'"):
        resolve_switches({"chat": "fake"})


async def test_forcing_every_switch_to_fake_registers_the_protocol_fakes(tmp_path: Path) -> None:
    from tests.fakes.ai_routes import FakePlantIntelligence
    from tests.fakes.art import FakeArtLibrary
    from tests.fakes.care_advisor import FakeCareAdvisor
    from tests.fakes.render import FakeRender

    harness = Harness(tmp_path, resolve_switches(ALL_FAKE), _clock(), None)
    app = harness._build()
    try:
        c = app.container
        assert isinstance(c.get(Weather), FakeWeather) and isinstance(c.get(Light), FakeLight)
        assert isinstance(c.get(Render), FakeRender)
        assert isinstance(c.get(ArtLibrary), FakeArtLibrary)
        assert isinstance(c.get(PlantIntelligence), FakePlantIntelligence)
        for protocol in (
            SpeciesKnowledge,
            PhotoComparison,
            Chat,
            PlantRouter,
            LedgerQueries,
            DecisionAdvisor,
        ):
            assert type(c.get(protocol)).__name__.startswith("Fake"), protocol
        assert isinstance(c.get(CareAdvisor), FakeCareAdvisor)
        assert str(harness.report()) == (
            "real: services, engine, bot, web; fake: care, weather, render, art, ai"
        )
    finally:
        await app.container.db.close()


async def test_the_real_packages_register_by_default(e2e_factory: Factory) -> None:
    from plantnurse.art.service import ArtService  # noqa: F401 - proves the real package is the one in use

    async with e2e_factory(load=False) as h:
        assert not isinstance(h.container.get(Weather), FakeWeather)
        assert not type(h.container.get(CareAdvisor)).__name__.startswith("Fake")
        assert h.report().fake == []


def _clock() -> Any:
    from plantnurse.clock import ManualClock
    from tests.fakes.plugin_core import START

    return ManualClock(START)


# --- time ------------------------------------------------------------------------------------------


@pytest.mark.timing
async def test_thirty_simulated_days_with_an_empty_household_take_under_five_seconds(
    e2e_factory: Factory,
) -> None:
    async with e2e_factory(load=False) as h:
        target = h.local(30, 12, 0)
        began = time.monotonic()
        await h.advance_to(target)
        assert time.monotonic() - began < 5.0
        assert h.clock.now() == target.astimezone(UTC)
        runs = await h.query(select(JobRunRow).where(JobRunRow.job == "foundation.backup"))
        assert runs, "the jobs of the last day ran"


async def test_advance_to_cannot_go_back(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False) as h:
        with pytest.raises(HarnessError, match="back in time"):
            await h.advance_to(h.local(-1, 12, 0))


async def test_advance_to_ticks_at_local_job_times_across_a_clock_change(
    e2e_factory: Factory,
) -> None:
    """Europe/Berlin changes to summer time on 2027-03-28: 06:00 is 05:00 UTC before it and 04:00 after."""
    start = datetime(2027, 3, 27, 4, 0, tzinfo=UTC)
    async with e2e_factory(
        load=False, switches={"weather": "fake"}, household=["monstera"], start=start
    ) as h:
        await h.load_household(only=["monstera"])  # a plant: ticks at every due time
        await h.advance_to(h.local(date(2027, 3, 28), 7, 0))
        await h.advance_to(h.local(date(2027, 3, 29), 7, 0))
        runs = await h.query(select(JobRunRow).where(JobRunRow.job == "engine.evaluate"))
        scheduled = {r.run_key: r.scheduled_for for r in runs}
        assert scheduled["engine.evaluate:2027-03-27"] == datetime(2027, 3, 27, 5, 0, tzinfo=UTC)
        assert scheduled["engine.evaluate:2027-03-28"] == datetime(2027, 3, 28, 4, 0, tzinfo=UTC)
        assert scheduled["engine.evaluate:2027-03-29"] == datetime(2027, 3, 29, 4, 0, tzinfo=UTC)


async def test_each_job_runs_once_however_often_the_tick_comes(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        await h.advance_to(h.local(0, 7, 0))
        await h.tick()
        await h.tick()
        runs = await h.query(select(JobRunRow).where(JobRunRow.job == "engine.evaluate"))
        assert len(runs) == 1


# --- restart -----------------------------------------------------------------------------------------


async def test_a_crash_restart_loses_no_committed_data(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        await h.load_household(only=["monstera"])
        plant = PlantId(h.ids["monstera"])
        actor = await h.admin_actor()
        logged = await h.services.care.log_care(
            actor, plant, CareInput(kind=CareKind.rotate, happened_at=h.clock.now())
        )
        before = [(r.id, r.kind, r.recorded_at) for r in await h.care_rows("monstera")]
        old_app = h.app
        await h.restart(crash=True)
        assert h.app is not old_app and h.app.container is not old_app.container
        assert [(r.id, r.kind, r.recorded_at) for r in await h.care_rows("monstera")] == before
        assert (await h.services.care.entries(plant))[0].id == logged.entry.id
        assert [p.nickname for p in await h.services.inventory.plants()] == ["Monstera"]
        await h.restart()  # and through the shutdown path
        assert [r.id for r in await h.care_rows("monstera")] == [r[0] for r in before]
        await h.alex.send_text("/home")  # the new app answers
        assert "PlantNurse" in h.alex.screen().text


async def unprocessed_events(h: Harness, event_type: str) -> list[int]:
    """The events of a type nobody has delivered yet: no delivery row, or one still pending."""
    events = {r.id for r in await h.query(select(OutboxRow)) if r.event_type == event_type}
    rows = await h.query(select(OutboxDeliveryRow).where(OutboxDeliveryRow.outbox_id.in_(events)))
    return sorted(
        (events - {r.outbox_id for r in rows}) | {r.outbox_id for r in rows if r.state == "pending"}
    )


async def test_a_crash_restart_with_an_event_that_needs_a_render_does_not_hang(
    e2e_factory: Factory,
) -> None:
    """Two chores are done and the process dies before either event is dispatched. The new process replays both
    while it starts: the second edit of the care message waits for the render window the first one opened."""
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        ids = await h.load_household(only=["monstera"])
        monstera = PlantId(ids["monstera"])
        tasks = h.services.tasks
        await h.advance_to(h.local(0, 7, 30))
        async with h.miniapp(
            h.alex
        ) as api:  # a ready reading: a must-do watering makes today a care day
            await api.post(
                f"/api/plants/{monstera}/readings",
                json={"check_kind": "finger_depth", "level": "dry", "operation_id": "web:alex-dry"},
            )
        today = h.clock.now().astimezone(HOUSEHOLD_ZONE).date()
        occurrences = {}
        for kind in (TaskKind.rotate, TaskKind.clean_leaves):
            occurrences[kind] = await tasks.create(
                SYSTEM,
                NewOccurrence(
                    plant_id=monstera,
                    kind=kind,
                    origin=TaskOrigin.recurrence,
                    due_on=today,
                    earliest_on=today - timedelta(days=7),
                    latest_on=today,
                    idempotency_key=f"e2e:{kind.value}:today",
                ),
            )
        await h.advance_to(h.local(today, 8, 0))
        assert len(await h.care_message_pages(h.alex)) == 1
        await h.restart(crash=True)  # the process the care message was sent from is gone
        actor = await h.admin_actor()

        async def complete(kind: TaskKind) -> None:
            revision = (await h.services.inventory.plant(monstera)).care_state_revision
            await h.services.tasks.complete(  # the services of the process that is running now
                actor,
                occurrences[kind].id,
                revision,
                CompletionInput(response=TaskResponse.done),
                operation_id=OperationId(f"e2e:done:{kind.value}"),
            )

        await complete(TaskKind.rotate)
        await complete(
            TaskKind.clean_leaves
        )  # no settle: both events are in the outbox when it dies
        waiting = await unprocessed_events(h, "occurrence_resolved")
        assert len(waiting) == 2, waiting
        before = h.clock.now()
        began = time.monotonic()
        await asyncio.wait_for(h.restart(crash=True), timeout=60)
        assert time.monotonic() - began < 15
        assert (
            before <= h.clock.now() <= before + timedelta(seconds=30)
        )  # moved only across the wait
        assert not await unprocessed_events(h, "occurrence_resolved")
        text = "\n".join(p.text for p in await h.care_message_pages(h.alex))
        assert text.count("done by") == 2  # both chores show as done, in the one message


# --- members and the Mini App -------------------------------------------------------------------------


async def test_members_act_in_their_own_private_chats(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        await h.load_household(only=["monstera"])
        await h.alex.send_text("/home")
        await h.anna.send_text("/today")
        assert "PlantNurse" in h.alex.screen().text and "Today" in h.anna.screen().text
        assert (
            len(h.alex.received()) == 1 and len(h.anna.received()) == 1
        )  # each in her or his own chat
        home = h.alex.screen()
        await h.alex.tap(home, "Plants")
        assert (
            "Plants" in h.alex.text_of(home) and h.alex.current(home).message_id == home.message_id
        )
        assert [b.text for b in h.alex.buttons(home)][:1] == ["✓ All"]
        with pytest.raises(HarnessError, match="no button"):
            await h.alex.tap(home, "No such button")
        await h.alex.send_photo("a photo")
        await h.alex.send_album(2)
        await h.anna.reply_to(h.anna.screen(), "hello")
        h.assert_private_only()
        assert h.alex.sent_texts == ["/home", "a photo"] and h.anna.sent_texts == [
            "/today",
            "hello",
        ]


async def test_the_mini_app_accepts_signed_init_data_and_nothing_else(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        await h.load_household(only=["monstera"])
        async with h.miniapp(h.anna) as api:
            me = await api.get("/api/me")
        assert me.status_code == 200
        assert me.json()["member"]["display_name"] == "Anna" and me.json()["role"] == "helper"
        assert h.init_datas, "the harness signed it itself"
        async with httpx.AsyncClient(
            base_url="http://app.test", transport=httpx.ASGITransport(app=h.app.asgi)
        ) as bare:  # no header
            assert (await bare.get("/api/me")).status_code == 401
            forged = sign_init_data("123456:other-token", 100002, h.clock.now())
            assert (
                await bare.get("/api/me", headers={"Authorization": f"tma {forged}"})
            ).status_code == 401
            good = sign_init_data(BOT_TOKEN, 100002, h.clock.now())
            tampered = good.replace("Test", "Mallory")
            assert (
                await bare.get("/api/me", headers={"Authorization": f"tma {tampered}"})
            ).status_code == 401
            assert (
                await bare.get("/api/me", headers={"Authorization": f"tma {good}"})
            ).status_code == 200
            stranger = sign_init_data(BOT_TOKEN, 999, h.clock.now())  # signed, but not a member
            assert (
                await bare.get("/api/me", headers={"Authorization": f"tma {stranger}"})
            ).status_code in (401, 403)


# --- logs ----------------------------------------------------------------------------------------------


async def test_assert_logs_clean_catches_a_leak_and_passes_clean_logs(e2e_factory: Factory) -> None:
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        await h.load_household(only=["monstera"])
        await h.alex.send_text("my secret question about the monstera")
        async with h.miniapp(h.alex) as api:
            await api.get("/api/me")
        h.assert_logs_clean_of_members()
        h.assert_logs_clean(["a text nobody logged"])
        h.log_stream.write(
            '{"event": "oops: my secret question about the monstera"}\n'
        )  # a leaking line
        with pytest.raises(AssertionError, match="a log line carries"):
            h.assert_logs_clean_of_members()
        h.log_stream.write('{"event": "initdata ' + h.init_datas[0] + '"}\n')
        with pytest.raises(AssertionError, match="a log line carries"):
            h.assert_logs_clean([h.init_datas[0]])


# --- the Open-Meteo edge -------------------------------------------------------------------------------


async def test_weather_comes_from_the_recorded_fixtures_and_nothing_else(
    e2e_factory: Factory,
) -> None:
    async with e2e_factory(load=False) as h:
        found = await h.container.get(Weather).search("Berlin")
        assert [c.city for c in found] == ["Berlin"] and found[0].time_zone == "Europe/Berlin"
        await h.load_household(only=["monstera"])  # sets the location
        await h.advance_to(h.local(0, 7, 0))
        assert h.weather.requests[0] == "geocoding"
        assert "forecast" in h.weather.requests and h.weather.requests.count("archive") == 3
        async with httpx.AsyncClient() as client:
            with pytest.raises(AllMockedAssertionError):
                await client.get(
                    "https://example.com/not-mocked"
                )  # anything else cannot leave the process


# --- determinism ----------------------------------------------------------------------------------------


async def _morning(tmp_path: Path) -> list[tuple[str, int | None, str]]:
    async with start_harness(
        tmp_path, switches={"weather": "fake"}, household=["monstera", "fern"]
    ) as h:
        await h.advance_to(h.local(0, 8, 0))
        await h.alex.today()
        pages = await h.care_message_pages(h.alex)
        if pages:
            await h.alex.tap(pages[0], pages[0].rows[0][0].text)
        return h.traffic()


async def test_the_recorded_traffic_is_identical_from_run_to_run(tmp_path: Path) -> None:
    first = await _morning(tmp_path / "one")
    second = await _morning(tmp_path / "two")
    assert first == second
    assert any(name == "SendMessage" for name, _, _ in first)


async def test_a_six_photo_album_is_one_album_and_makes_one_plant(e2e_factory: Factory) -> None:
    async with e2e_factory(household=["monstera", "fern"]) as h:
        alex = h.alex
        before = len(await h.services.inventory.plants())
        h.ai.script(
            "identify", ok(identify_output(0.82, 0.1, names=["Monstera deliciosa", "Pothos x"]))
        )
        await alex.send_album(6)
        assert "You sent 6 photos" in alex.screen().text  # one album of six, not six single photos
        assert h.ai.calls("identify") == 0
        for number in (1, 2, 3):
            await alex.tap(alex.screen(), f"📷 {number}")
        await alex.tap(alex.screen(), "Identify with 3")
        await alex.tap(alex.screen(), "82%")
        await alex.tap(alex.screen(), "Living room")
        assert h.ai.calls("identify") == 1  # one identification
        plants = await h.services.inventory.plants()
        assert len(plants) == before + 1
        new = max(plants, key=lambda p: int(p.id))
        attachments = await h.services.photos.attachments(new.id, limit=20)
        assert len(attachments) == 6
        assert {a.source for a in attachments} == {PhotoSource.identification}


async def test_sun_positions_one_world_computed_are_in_the_next_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cache of computed sun positions: stored rows are the app's own, and switching it off seeds nothing."""
    monkeypatch.setattr(harness_module, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.delenv("PLANTNURSE_E2E_NO_CACHE", raising=False)

    async def sun_years(h: Harness) -> dict[int, bytes]:
        rows = await h.query(select(SunPositionRow))
        return {r.year: r.data for r in rows}

    async with start_harness(tmp_path / "one", household=["monstera"]) as first:
        assert await sun_years(first) == {}  # nothing computed yet, nothing to seed
        await first.advance_to(first.local(0, 7, 0))  # the archive job computes the years
        computed = await sun_years(first)
        assert computed
    assert len(list((tmp_path / "cache" / "sun").glob("*.bin"))) == len(computed)

    async with start_harness(tmp_path / "two", household=["monstera"]) as second:
        assert await sun_years(second) == computed  # there before the first tick

    monkeypatch.setenv("PLANTNURSE_E2E_NO_CACHE", "1")
    async with start_harness(tmp_path / "three", household=["monstera"]) as third:
        assert await sun_years(third) == {}


async def test_events_are_dispatched_only_when_the_harness_drains(e2e_factory: Factory) -> None:
    """No background dispatcher: a committed event waits for settle, so the order of handlers and renders
    does not depend on the timing of the database threads."""
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        ids = await h.load_household(only=["monstera"])
        monstera = PlantId(ids["monstera"])
        await h.services.care.log_care(
            await h.admin_actor(),
            monstera,
            CareInput(kind=CareKind.rotate, happened_at=h.clock.now()),
        )
        await asyncio.sleep(0.2)  # real time: a background dispatcher would have run by now
        before = await unprocessed_events(h, "care_logged")
        assert before, "the care_logged event is still waiting"
        await h.settle()
        assert not await unprocessed_events(h, "care_logged")


async def test_a_tick_waits_for_its_jobs_whatever_their_real_time(e2e_factory: Factory) -> None:
    """The job runner's real-time foreground budget is off while a harness lives and back after it."""
    runner = importlib.import_module("plantnurse.engine.job_runner.runner")
    before = vars(runner)["JOB_FOREGROUND_BUDGET_S"]
    drain_before = vars(app_module)["DRAIN_FOREGROUND_BUDGET_S"]
    assert before is not None and drain_before is not None
    async with e2e_factory(load=False, switches={"weather": "fake"}):
        assert vars(runner)["JOB_FOREGROUND_BUDGET_S"] is None
        assert vars(app_module)["DRAIN_FOREGROUND_BUDGET_S"] is None
    assert vars(runner)["JOB_FOREGROUND_BUDGET_S"] == before
    assert vars(app_module)["DRAIN_FOREGROUND_BUDGET_S"] == drain_before


async def test_a_job_waiting_for_its_predecessor_wakes_at_due_plus_the_order_wait(
    e2e_factory: Factory,
) -> None:
    """engine.evaluate waits for light.yesterday: it runs at due + 30 minutes, not at the next other tick."""
    async with e2e_factory(load=False, switches={"weather": "fake"}) as h:
        ran: list[datetime] = []

        async def dependent(now: datetime) -> None:
            ran.append(now)

        async def predecessor(now: datetime) -> None:  # due after the dependent: never done by then
            return None

        h.container.jobs.add("t.pred", Daily(clock_time(12, 0)), [], predecessor)
        h.container.jobs.add("t.dep", Daily(clock_time(8, 0)), ["t.pred"], dependent)
        await h.advance_to(h.local(0, 9, 0), exact=True)
        assert [t.astimezone(HOUSEHOLD_ZONE).time() for t in ran] == [clock_time(8, 30)]


async def test_a_failing_start_or_close_still_gives_back_the_job_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner = importlib.import_module("plantnurse.engine.job_runner.runner")
    before = vars(runner)["JOB_FOREGROUND_BUDGET_S"]

    async def broken_start(app: Any) -> None:
        raise RuntimeError("start failed")

    with monkeypatch.context() as patch:
        patch.setattr(Harness, "_start_app", staticmethod(broken_start))
        with pytest.raises(RuntimeError, match="start failed"):
            async with start_harness(tmp_path / "one", load=False):
                pass
    assert vars(runner)["JOB_FOREGROUND_BUDGET_S"] == before

    real_kill = Harness._kill

    async def kill_then_fail(self: Harness, app: Any) -> None:
        await real_kill(self, app)
        raise RuntimeError("close failed")

    with monkeypatch.context() as patch:
        patch.setattr(Harness, "_kill", kill_then_fail)
        with pytest.raises(RuntimeError, match="close failed"):
            async with start_harness(tmp_path / "two", load=False):
                assert vars(runner)["JOB_FOREGROUND_BUDGET_S"] is None
    assert vars(runner)["JOB_FOREGROUND_BUDGET_S"] == before


def test_a_corrupt_or_foreign_cache_entry_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(harness_module, "_CACHE_DIR", tmp_path)
    harness_module._write_entry("sun", [1, 2], b"data")
    (tmp_path / "sun" / "bad.bin").write_bytes(b"\xff\xff\xff\xffnot json")
    (tmp_path / "sun" / "foreign.bin").write_bytes((2).to_bytes(4, "big") + b"{}")
    assert harness_module._read_entries("sun") == [([1, 2], b"data")]
