"""Self-tests of the end-to-end harness (T42): switches, time, restart, Mini App signing, logs, traffic."""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from respx.models import AllMockedAssertionError
from sqlalchemy import select

import plantnurse.app as app_module
from plantnurse.db.models.engine import JobRunRow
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
from plantnurse.domain.enums import CareKind
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.render import Render
from plantnurse.domain.services import CareInput
from tests.e2e.harness import (
    SWITCHES,
    Harness,
    HarnessError,
    resolve_switches,
    sign_init_data,
    start_harness,
)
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
