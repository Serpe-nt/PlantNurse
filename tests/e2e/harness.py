"""The end-to-end harness (T42): the real application, started through build_app, with fakes only at its edges.

Real always: services, engine (with care windows and nudge planning), the bot (framework, plants, flows,
nudges, chat, insights) and the Mini App API. Behind one switch each, real when the package is on the
registration list of plantnurse.app (PACKAGES) and importable, else its protocol fakes from tests/fakes/:
care, weather (with light), render, art, ai. A test may force either. Fakes at the edges: the Claude client
(FakeClaudeClient), the Telegram transport (RecordingSession), the clock (ManualClock) and Open-Meteo
(recorded JSON in tests/e2e/fixtures/weather/, served through respx; nothing leaves the process).

Stable API for T52 and T53 (read-only users of this module):

    async with start_harness(tmp_path, switches=None, household=None) as h:      # or the e2e fixture
        h.alex, h.anna                       Member helpers (below)
        h.ids                                the household's IDs by key ("monstera", "alex", ...)
        await h.advance_to(local_datetime)   move the clock, tick every due job time, drain outbox and bot
        await h.advance_by(timedelta)
        await h.settle()                     drain events, fetch and handle updates, drain the bot, repeat
        await h.restart(crash=False)         stop (or drop) the app, build and start a new one on the same files
        h.miniapp(member)                    MiniApp: an httpx client sending Authorization: tma <signed initData>
        h.ai                                 AIControls: script(...), unavailable(), available(), calls(route)
        h.assert_logs_clean(texts)           no captured log line contains any of the texts
        h.services                           the real service protocols (users, care, tasks, ...)
        h.report()                           which packages ran real and which as fakes
        h.local(day, hour, minute)           a household-local aware datetime

    Member: send_text, send_photo, send_album(n), reply_to(message, text), tap(message, label),
    tap_data(message, callback_data), repeat(update), received(), current(message), screen(), buttons(message),
    text_of(message), sent_texts.

    Speed (nothing else about a world changes):
    - The sun positions a world computes (about 2.5 s) are kept in a folder under the temp directory (one
      per user), named by a hash of the light and weather code, and put into every later world's database
      when the household loads. That seeding writes the sun_positions table directly, around the weather
      package, so a world starts with data its own code did not compute. Set PLANTNURSE_E2E_NO_CACHE=1 to
      switch that off; delete <tmp>/plantnurse-e2e-cache-<uid> to start cold.
    - close() drops the app like a killed process instead of waiting for the jobs still running when the
      test ended (a graceful stop is restart() without crash).
    - conftest.py sets one BLAS thread: the light model's matrix work used 4x its time in spinning threads.

    send_album delivers its parts together (see Harness.settle(together=True)); to deliver other queued
    updates together (session.text, session.callback, a repeated album part), enqueue them on h.session and
    call await h.settle(together=True).

Determinism: events are dispatched only when the harness drains (settle, tick, advance_to, every Member
action), in outbox order, one handler at a time; a commit does not wake a background dispatcher. So after
calling a service directly (h.services.tasks.complete, ...) call await h.settle() before looking at what the
event subscribers did (edited messages, planned nudges, decisions). Recorded Telegram traffic is the same
from run to run (the 30-day healthy-month scenario gives one hash in every run).

Time rules a test must allow for:

- tap, tap_item, tap_data and repeat each advance the clock by TAP_GAP (1.5 s: the callback throttle plus 0.5 s)
  before they send, so a callback is never throttled. A test that taps near 08:00, 20:00, the quiet-hours edges
  or the edge of a care day must allow for it: stop a few taps short of the edge, or advance with advance_to
  afterwards. Sending text and reading do not move the clock.
- advance_to ticks at the due times of the jobs that have a clock time (daily, weekly, monthly, a household
  setting). Interval (polling) jobs run at those ticks, and at every Interval boundary only with
  fine=True; by default (and always for an empty household) idle days are skipped.
"""

from __future__ import annotations

import asyncio
import calendar
import hashlib
import hmac
import importlib
import importlib.util
import io
import json
import logging
import os
import re
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode
from zoneinfo import ZoneInfo

import httpx
import respx
from aiogram.types import InlineKeyboardButton, Update
from sqlalchemy import Select, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

import plantnurse.app as app_module
import plantnurse.engine.job_runner.runner as job_runner_module
from plantnurse.app import App, build_app
from plantnurse.clock import ManualClock, local_to_utc
from plantnurse.config import DEFAULTS, Settings
from plantnurse.container import EveryTick, Interval, Monthly, SettingRef, Weekly
from plantnurse.db.models.engine import JobRunRow
from plantnurse.db.models.services import CareEventRow, LocationRow
from plantnurse.db.models.weather import SunPositionRow
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.ai import (
    Chat,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    SpeciesKnowledge,
    TranslateItem,
    TranslateOutput,
    Translations,
)
from plantnurse.domain.ai import Router as PlantRouter
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import BotDrain
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.enums import CareKind, NudgeKind
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.nudges import Nudge, NudgeStore
from plantnurse.domain.render import Render
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    MessageMap,
    Notes,
    Photos,
    ServicesBundle,
    Tasks,
    Users,
)
from plantnurse.engine.constants import JOB_ORDER_WAIT
from plantnurse.logging import configure_logging
from tests.fakes.ai_routes import build_fake_ai
from tests.fakes.art import FakeArtLibrary
from tests.fakes.claude_client import Answer, FakeClaudeClient, Ok, RecordedRequest, ok
from tests.fakes.household import (
    ADMIN_TELEGRAM_ID,
    HELPER_TELEGRAM_ID,
    HouseholdIds,
    load_household,
)
from tests.fakes.light_weather import FakeLight, FakeWeather
from tests.fakes.plugin_core import BOT_TOKEN, START, ZONE, build_world
from tests.fakes.render import FakeRender
from tests.fakes.telegram import RecordedMessage, RecordingSession

FIXTURES = Path(__file__).parent / "fixtures" / "weather"
HOUSEHOLD_ZONE = ZoneInfo(ZONE)
ALEX_ID = ADMIN_TELEGRAM_ID
ANNA_ID = HELPER_TELEGRAM_ID
ITEM_LINE = re.compile(r"^(\d+)\. ")
STARTUP_DEADLINE_S = (
    120  # real seconds restart() waits for a new app to finish starting, then fails
)
STARTUP_WAIT_MAX = timedelta(seconds=30)  # the longest clock wait restart() moves the clock across
TAP_GAP = timedelta(seconds=DEFAULTS.callback_throttle.total_seconds() + 0.5)


# --- the pure-computation cache --------------------------------------------------------------------
# Sun positions per location and year are a pure function of the location, the year and the code that
# computes them. The app computes a year once (about 2.5 s for the three archive years and the current
# one) and stores it in its own database; every new world used to compute them again. The harness keeps
# what a world computed in a folder named by a hash of that code and puts it into the next world's
# database right after the location is set, as the rows the app would have written itself. The app
# then finds the years stored and skips the computation. A missing or stale entry costs only the
# computation; nothing here can change a result (a different code version is a different folder).


def _compute_code_hash() -> str:
    import numpy
    import pvlib

    root = Path(app_module.__file__).parent
    digest = hashlib.sha256(f"{pvlib.__version__}|{numpy.__version__}".encode())
    for sub in ("light", "weather"):
        for path in sorted((root / sub).rglob("*.py")):
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


_CACHE_DIR: Path | None = None


def cache_enabled() -> bool:
    """False when the environment variable PLANTNURSE_E2E_NO_CACHE is set (to see the cost without it)."""
    return not os.environ.get("PLANTNURSE_E2E_NO_CACHE")


def cache_dir() -> Path:
    """The folder of computed light and sun data: next to the temp folder, one per version of the code."""
    global _CACHE_DIR
    if _CACHE_DIR is None:
        _CACHE_DIR = (
            Path(tempfile.gettempdir())
            / f"plantnurse-e2e-cache-{os.getuid()}"
            / _compute_code_hash()
        )
    return _CACHE_DIR


def _entry_path(kind: str, key: Sequence[object]) -> Path:
    name = hashlib.sha256(json.dumps(list(key)).encode()).hexdigest()[:32]
    return cache_dir() / kind / f"{name}.bin"


def _write_entry(kind: str, key: Sequence[object], data: bytes) -> None:
    path = _entry_path(kind, key)
    head = json.dumps(list(key)).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(len(head).to_bytes(4, "big") + head + data)
    tmp.replace(path)  # atomic: another test process never sees half an entry


def _read_entries(kind: str) -> list[tuple[list[Any], bytes]]:
    found: list[tuple[list[Any], bytes]] = []
    for path in sorted((cache_dir() / kind).glob("*.bin")):
        try:  # a corrupt or foreign file is not an entry: skip it
            raw = path.read_bytes()
            size = int.from_bytes(raw[:4], "big")
            key = json.loads(raw[4 : 4 + size])
        except (OSError, ValueError):
            continue
        if isinstance(key, list):
            found.append((key, raw[4 + size :]))
    return found


# Switch name -> the module that registers it. "weather" covers light too (light registers nothing).
SWITCHES: Mapping[str, str] = {
    "care": "plantnurse.care",
    "weather": "plantnurse.weather",
    "render": "plantnurse.render",
    "art": "plantnurse.art",
    "ai": "plantnurse.ai",
}


class HarnessError(AssertionError):
    """The harness was asked for something it cannot do (for example a package that is not merged)."""


def merged_packages() -> list[str]:
    """The packages of plantnurse.app.PACKAGES that can be imported (read at call time)."""
    return [p for p in app_module.PACKAGES if importlib.util.find_spec(p) is not None]


def resolve_switches(forced: Mapping[str, str] | None = None) -> dict[str, str]:
    """Each switch: the forced value, else real when the package is merged, else fake. Forcing real on a
    package that is not merged raises HarnessError naming it."""
    merged = merged_packages()
    forced = dict(forced or {})
    unknown = sorted(set(forced) - set(SWITCHES))
    if unknown:
        raise HarnessError(f"no switch named {unknown[0]!r}; switches are {sorted(SWITCHES)}")
    out: dict[str, str] = {}
    for name, package in SWITCHES.items():
        want = forced.get(name)
        if want not in (None, "real", "fake"):
            raise HarnessError(f"switch {name!r} must be 'real' or 'fake', not {want!r}")
        if want == "real" and package not in merged:
            raise HarnessError(f"package {package} is not merged: cannot run {name!r} as real")
        out[name] = want or ("real" if package in merged else "fake")
    return out


def packages_for(switches: Mapping[str, str]) -> list[str]:
    """The registration list: the merged packages, minus the ones switched to fake."""
    fake = {SWITCHES[n] for n, v in switches.items() if v == "fake"}
    return [p for p in merged_packages() if p not in fake]


def fake_overrides(
    switches: Mapping[str, str], clock: ManualClock, data_dir: Path
) -> dict[type[object], object]:
    """Protocol fakes for every package switched to fake."""
    out: dict[type[object], object] = {}
    if switches.get("weather") == "fake":
        out[Weather] = FakeWeather(clock)
        out[Light] = FakeLight(clock)
    if switches.get("render") == "fake":
        out[Render] = FakeRender(clock, data_dir)
    if switches.get("art") == "fake":
        out[ArtLibrary] = FakeArtLibrary(clock, data_dir)
    if switches.get("ai") == "fake":
        ai = build_fake_ai(clock)
        out[PlantIntelligence] = ai.intelligence
        out[SpeciesKnowledge] = ai.species
        out[PhotoComparison] = ai.comparison
        out[Chat] = ai.chat
        out[PlantRouter] = ai.router
        out[LedgerQueries] = ai.ledger
        out[Translations] = ai.translations
        from plantnurse.domain.ai import DecisionAdvisor

        out[DecisionAdvisor] = ai.advisor
    if switches.get("care") == "fake":
        # The fake advisor works on a fake store of its own: it never sees the real services' data.
        out[CareAdvisor] = build_world(clock).advisor
    return out


# --- weather: recorded Open-Meteo responses through respx ---------------------------------------


def _load(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text())


class WeatherFixtures:
    """Serves geocoding, forecast and archive from the recorded files; counts the requests it served."""

    def __init__(self, clock: ManualClock) -> None:
        self._clock = clock
        self._forecast = _load("forecast.json")
        self._geocoding = _load("geocoding_berlin.json")
        self._archive: dict[int, Any] = {}
        self.requests: list[str] = []
        self.router = respx.MockRouter(assert_all_called=False, assert_all_mocked=True)
        self.router.get(url__startswith="https://geocoding-api.open-meteo.com/").mock(
            side_effect=self._geocode
        )
        self.router.get(url__startswith="https://api.open-meteo.com/").mock(
            side_effect=self._forecast_response
        )
        self.router.get(url__startswith="https://archive-api.open-meteo.com/").mock(
            side_effect=self._archive_response
        )

    def _geocode(self, request: httpx.Request) -> httpx.Response:
        self.requests.append("geocoding")
        return httpx.Response(200, json=self._geocoding)

    def _forecast_response(self, request: httpx.Request) -> httpx.Response:
        self.requests.append("forecast")
        params = request.url.params
        today = self._clock.now().replace(hour=0, minute=0, second=0, microsecond=0)
        first = int((today - timedelta(days=int(params.get("past_days", "0")))).timestamp())
        last = int((today + timedelta(days=int(params.get("forecast_days", "1")))).timestamp())
        hourly = self._forecast["hourly"]
        keep = [i for i, t in enumerate(hourly["time"]) if first <= t < last]
        sliced = {name: [values[i] for i in keep] for name, values in hourly.items()}
        return httpx.Response(200, json={**self._forecast, "hourly": sliced})

    def _archive_response(self, request: httpx.Request) -> httpx.Response:
        self.requests.append("archive")
        year = int(request.url.params["start_date"][:4])
        if year not in self._archive:
            path = FIXTURES / f"archive_{year}.json"
            if not path.exists():
                return httpx.Response(404, json={"error": True, "reason": "no such year"})
            self._archive[year] = _load(path.name)
        return httpx.Response(200, json=self._archive[year])


# --- the AI edge ------------------------------------------------------------------------------------

_KEEP = re.compile(r"(<data\b[^>]*>.*?</data>|<[^>]*>|\{[^{}]*\}|&#?\w+;)", re.DOTALL)
_LOWER = dict(
    zip(
        "abcdefghijklmnopqrstuvwxyz",
        [
            "а",
            "б",
            "к",
            "д",
            "е",
            "ф",
            "г",
            "х",
            "і",
            "й",
            "к",
            "л",
            "м",
            "н",
            "о",
            "п",
            "к",
            "р",
            "с",
            "т",
            "у",
            "в",
            "в",
            "кс",
            "и",
            "з",
        ],
        strict=True,
    )
)
_CYRILLIC = str.maketrans({**_LOWER, **{k.upper(): v.capitalize() for k, v in _LOWER.items()}})


def cyrillic(text: str) -> str:
    """The text with its Latin letters written as Cyrillic ones, tags, {placeholders}, entities and fenced
    text kept as they are: what the e2e "model" answers a translate request with. It is no translation, but
    it passes the route's checks (same numbers, tags, emoji, length), is Ukrainian script for the sweep, and
    shows that a text really went through the translation cache."""
    parts = _KEEP.split(text)
    return "".join(p if i % 2 else p.translate(_CYRILLIC) for i, p in enumerate(parts))


class E2EClaudeClient(FakeClaudeClient):
    """The fake Claude client; a translate request nobody scripted is answered by cyrillic() item by item."""

    def _take(self, rec: RecordedRequest) -> Answer:
        if rec.route != "translate":
            return super()._take(rec)
        try:
            return super()._take(rec)
        except AssertionError:
            return self._transliterate(rec)

    @staticmethod
    def _transliterate(rec: RecordedRequest) -> Ok:
        text = "\n".join(
            str(block.get("text", "")) if isinstance(block, dict) else str(block)
            for message in rec.body.get("messages", [])
            for block in (
                message["content"] if isinstance(message["content"], list) else [message["content"]]
            )
        )
        found = re.search(r'<data label="items" source="model">(.*?)</data>', text, re.DOTALL)
        assert found is not None, text[:300]
        items = json.loads(found.group(1))["items"]
        return ok(
            TranslateOutput(
                items=tuple(TranslateItem(id=i["id"], text=cyrillic(i["text"])) for i in items)
            )
        )


class AIControls:
    """The fake Claude client: script answers per route, switch outages."""

    def __init__(self, client: FakeClaudeClient) -> None:
        self.client = client

    def script(
        self,
        route: str,
        answer: Answer,
        *,
        repeat: bool = False,
        match: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self.client.script(route, answer, repeat=repeat, match=match)

    def unavailable(self) -> None:
        self.client.unavailable()

    def available(self) -> None:
        self.client.available()

    def calls(self, route: str) -> int:
        return self.client.calls(route)


# --- Telegram: members -------------------------------------------------------------------------


class Member:
    """One person in his or her own private chat. Every action is a real update on the recording transport."""

    def __init__(self, harness: Harness, key: str, telegram_id: int, name: str) -> None:
        self._h = harness
        self.key = key
        self.telegram_id = telegram_id
        self.name = name
        self.sent_texts: list[str] = []
        self.last_update: Update | None = None

    # -- acting
    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)
        self.last_update = self._h.session.text(self.telegram_id, text)
        await self._h.settle()

    async def send_photo(self, caption: str | None = None) -> None:
        if caption:
            self.sent_texts.append(caption)
        self.last_update = self._h.session.photo(self.telegram_id, caption=caption)
        await self._h.settle()

    async def send_album(self, n: int, caption: str | None = None) -> None:
        """Send n photos as one album. Telegram delivers the parts together, so they reach the handlers
        together (Harness.settle(together=True)): n photos make one album, not n single photos."""
        if caption:
            self.sent_texts.append(caption)
        updates = self._h.session.album(self.telegram_id, n, caption=caption)
        self.last_update = updates[-1]
        await self._h.settle(together=True)

    async def reply_to(self, message: RecordedMessage, text: str) -> None:
        self.sent_texts.append(text)
        self.last_update = self._h.session.reply_to(self.telegram_id, message.message_id, text)
        await self._h.settle()

    async def tap(self, message: RecordedMessage, label: str) -> Update:
        """Tap the button whose label is, or else contains, label, on the message as it is now."""
        current = self._current(message)
        buttons = [b for row in current.rows for b in row if b.callback_data]
        found = [b for b in buttons if b.text == label] or [b for b in buttons if label in b.text]
        if not found:
            raise HarnessError(f"no button {label!r} on {[b.text for b in buttons]}")
        assert found[0].callback_data is not None
        return await self.tap_data(message, found[0].callback_data)

    def item_label(self, plant: str, contains: str, message: RecordedMessage | None = None) -> str:
        """The button label of the care-message item for this plant whose line contains the words
        (items are numbered lines like "3. 💧 <b>Monstera</b> - water ..." with a button "3 💧")."""
        for page in [message] if message is not None else self.received():
            assert page is not None
            for line in self._current(page).text.splitlines():
                m = ITEM_LINE.match(line)
                if m and f"<b>{plant}</b>" in line and contains in line:
                    return next(
                        b.text
                        for b in self.buttons(page)
                        if b.callback_data and b.text.split(" ")[0] == m.group(1)
                    )
        raise HarnessError(f"no item for {plant!r} containing {contains!r}")

    async def tap_item(self, message: RecordedMessage, plant: str, contains: str) -> Update:
        """Tap the numbered button of a care-message item (found by plant nickname and words of its line)."""
        return await self.tap(message, self.item_label(plant, contains, message))

    async def tap_data(self, message: RecordedMessage, callback_data: str) -> Update:
        """Send a callback with exactly this data on that message (an old or repeated one too)."""
        self._h.clock.advance(TAP_GAP)  # past the callback throttle
        update = self._h.session.callback(self.telegram_id, message.message_id, callback_data)
        self.last_update = update
        self._h.issued.append(update)
        await self._h.settle()
        return update

    async def repeat(self, update: Update | None = None) -> None:
        """Deliver the same update again (Telegram redelivering a callback)."""
        self._h.clock.advance(TAP_GAP)
        again = update or self.last_update
        assert again is not None
        self._h.session.repeat(again)
        await self._h.settle()

    # -- reading
    def received(self) -> list[RecordedMessage]:
        """Messages the bot sent this member, as they are now (after edits), oldest first."""
        return [m for m in self._h.session.messages(self.telegram_id) if m.from_bot]

    def _current(self, message: RecordedMessage) -> RecordedMessage:
        for m in self._h.session.messages(self.telegram_id):
            if m.message_id == message.message_id:
                return m
        raise HarnessError(f"message {message.message_id} is gone from chat {self.telegram_id}")

    def current(self, message: RecordedMessage) -> RecordedMessage:
        return self._current(message)

    def current_by_id(self, message_id: int) -> RecordedMessage:
        for m in self._h.session.messages(self.telegram_id):
            if m.message_id == message_id:
                return m
        raise HarnessError(f"message {message_id} is gone from chat {self.telegram_id}")

    def text_of(self, message: RecordedMessage) -> str:
        return self._current(message).text

    def buttons(self, message: RecordedMessage) -> list[InlineKeyboardButton]:
        return [b for row in self._current(message).rows for b in row]

    def screen(self) -> RecordedMessage:
        """The newest message the bot sent this member (the live screen)."""
        mine = self.received()
        if not mine:
            raise HarnessError(f"{self.name} has received nothing")
        return mine[-1]

    async def today(self) -> str:
        """Open the Today screen with /today and return its text."""
        await self.send_text("/today")
        return self.screen().text


# --- Mini App ---------------------------------------------------------------------------------------


def sign_init_data(token: str, user_id: int, auth_date: datetime, name: str = "Test") -> str:
    """initData as Telegram builds it: HMAC-SHA-256 keyed by HMAC("WebAppData", bot token)."""
    fields = {
        "auth_date": str(int(auth_date.timestamp())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps({"id": user_id, "first_name": name}, separators=(",", ":")),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    digest = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": digest})


class _TmaAuth(httpx.Auth):
    def __init__(self, harness: Harness, member: Member) -> None:
        self._h = harness
        self._m = member

    def auth_flow(self, request: httpx.Request) -> Any:
        data = sign_init_data(BOT_TOKEN, self._m.telegram_id, self._h.clock.now(), self._m.name)
        self._h.init_datas.append(data)
        request.headers["Authorization"] = f"tma {data}"
        yield request


class MiniApp(httpx.AsyncClient):
    """An httpx client for the real FastAPI app, signed in as one member."""


# --- the harness ------------------------------------------------------------------------------------


@dataclass
class Report:
    real: list[str]
    fake: list[str]
    fixed_real: tuple[str, ...] = ("services", "engine", "bot", "web")

    def __str__(self) -> str:
        return (
            f"real: {', '.join((*self.fixed_real, *self.real))}; "
            f"fake: {', '.join(self.fake) or 'none'}"
        )


class Harness:
    def __init__(
        self,
        data_root: Path,
        switches: dict[str, str],
        clock: ManualClock,
        household: Sequence[str] | None,
        meta_api_key: str | None = None,
    ) -> None:
        self.meta_api_key = (
            meta_api_key  # a dummy value: with it the Art settings screen is on offer
        )
        self.data_root = data_root
        self.switches = switches
        self.clock = clock
        self.household_keys = household
        self.session = RecordingSession(clock)
        self.claude = E2EClaudeClient()
        self.ai = AIControls(self.claude)
        self.weather = WeatherFixtures(clock)
        self.issued: list[Update] = []
        self.init_datas: list[str] = []
        self.log_stream = io.StringIO()
        self.alex = Member(self, "alex", ALEX_ID, "Alex")
        self.anna = Member(self, "anna", ANNA_ID, "Anna")
        self.members = (self.alex, self.anna)
        self.ids: HouseholdIds = {}
        self.apps: list[App] = []
        self._clients: list[httpx.AsyncClient] = []
        self._baseline_tasks: set[asyncio.Task[Any]] = set()
        self._saved_logging: tuple[list[logging.Handler], int] | None = None
        self._saved_budget: float | None = None
        self._saved_drain_budget: float | None = None
        self._drain_budget_taken = False
        self.fake_overrides: dict[type[object], object] = {}

    # -- construction ----------------------------------------------------------------------------
    @property
    def settings(self) -> Settings:
        dist = self.data_root / "dist"
        (dist / "assets").mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text("<!doctype html><title>app</title>")
        return Settings(
            _env_file=None,
            env="test",
            telegram_bot_token=BOT_TOKEN,
            telegram_bot_username="test_plant_bot",
            admin_user_id=ALEX_ID,
            anthropic_api_key="sk-ant-api03-dummy",
            meta_api_key=self.meta_api_key,
            data_dir=self.data_root / "data",
            default_time_zone=ZONE,
            webapp_dist_dir=dist,
            log_level="INFO",
        )

    @property
    def app(self) -> App:
        return self.apps[-1]

    @property
    def container(self) -> Any:
        return self.app.container

    @property
    def data_dir(self) -> Path:
        return self.data_root / "data"

    def report(self) -> Report:
        return Report(
            real=[n for n, v in self.switches.items() if v == "real"],
            fake=[n for n, v in self.switches.items() if v == "fake"],
        )

    def _build(self) -> App:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if not self.fake_overrides:
            self.fake_overrides = fake_overrides(self.switches, self.clock, self.data_dir)
        app = build_app(
            self.settings,
            self.clock,
            self.session,
            self.claude,
            packages=packages_for(self.switches),
            overrides=self.fake_overrides,
        )
        self.apps.append(app)
        return app

    async def start(self) -> None:
        self._capture_logs()
        self._saved_budget = vars(job_runner_module)["JOB_FOREGROUND_BUDGET_S"]
        # a real-time budget means nothing on a manual clock: a slow job (a loaded machine) would overlap
        # the next simulated tick, so every tick waits for the jobs it launches
        vars(job_runner_module)["JOB_FOREGROUND_BUDGET_S"] = None
        # the same for the outbox drain: a tick waits for the handlers it starts
        self._saved_drain_budget = vars(app_module)["DRAIN_FOREGROUND_BUDGET_S"]
        self._drain_budget_taken = True
        vars(app_module)["DRAIN_FOREGROUND_BUDGET_S"] = None
        try:
            self.weather.router.start()
            self._baseline_tasks = set(asyncio.all_tasks())
            app = self._build()
            await self._start_app(app)
        except BaseException:  # a start that fails leaves nothing global behind
            self._release_globals()
            raise

    def _release_globals(self) -> None:
        """Give back what start() took from the process: the HTTP mock, the job budget, the log handlers."""
        try:
            self.weather.router.stop()
        finally:
            if self._saved_budget is not None:
                vars(job_runner_module)["JOB_FOREGROUND_BUDGET_S"] = self._saved_budget
                self._saved_budget = None
            if self._drain_budget_taken:
                vars(app_module)["DRAIN_FOREGROUND_BUDGET_S"] = self._saved_drain_budget
                self._drain_budget_taken = False
            self._restore_logs()

    async def close(self) -> None:
        """End the world. The apps are dropped the way a killed process is (see _kill): a graceful stop
        waits for the jobs still running when the test ended (a heatmap job takes seconds), work nobody
        looks at. The graceful path is covered by restart() without crash."""
        try:
            for client in self._clients:
                await client.aclose()
            if self.apps:
                await self._keep_computed_data()
            for app in self.apps:
                await self._kill(app)
        finally:
            self._release_globals()

    async def _kill(self, app: App) -> None:
        """Cancel everything the app started and close its database: no shutdown hooks, nothing awaited."""
        for task in asyncio.all_tasks() - self._baseline_tasks - {asyncio.current_task()}:
            task.cancel()
        await asyncio.sleep(0)
        await app.container.db.close()  # the file handles a killed process would release

    # -- logs ------------------------------------------------------------------------------------
    def _capture_logs(self) -> None:
        root = logging.getLogger()
        self._saved_logging = (list(root.handlers), root.level)
        configure_logging(self.settings, self.log_stream)

    def _restore_logs(self) -> None:
        if self._saved_logging is None:
            return
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in self._saved_logging[0]:
            root.addHandler(handler)
        root.setLevel(self._saved_logging[1])
        self._saved_logging = None

    def log_lines(self) -> list[str]:
        return [line for line in self.log_stream.getvalue().splitlines() if line]

    def assert_logs_clean(self, texts: Sequence[str]) -> None:
        """Fail when any captured log line contains any of the texts (message texts, captions, chat
        answers, initData strings, or pieces of them)."""
        lines = self.log_lines()
        for text in texts:
            if not text:
                continue
            encoded = json.dumps(text, ensure_ascii=False)[1:-1]  # as a JSON string body
            for line in lines:
                if text in line or encoded in line:
                    raise AssertionError(f"a log line carries {text[:40]!r}: {line[:200]}")

    def assert_logs_clean_of_members(self) -> None:
        """Every text a member sent and every initData the harness generated is absent from the logs."""
        texts: list[str] = [t for m in self.members for t in m.sent_texts]
        for data in self.init_datas:
            parsed = parse_qs(data)
            texts += [data, parsed["hash"][0], parsed["user"][0]]
        self.assert_logs_clean(texts)

    # -- household -------------------------------------------------------------------------------
    @property
    def services(self) -> ServicesBundle:
        c = self.container
        return ServicesBundle(
            users=c.get(Users),
            household=c.get(Household),
            inventory=c.get(Inventory),
            care=c.get(Care),
            health=c.get(Health),
            notes=c.get(Notes),
            tasks=c.get(Tasks),
            photos=c.get(Photos),
            message_map=c.get(MessageMap),
        )

    async def admin_actor(self) -> Actor:
        admin = await self.services.users.admin()
        return member_actor(admin.id, admin.role)

    async def actor_of(self, member: Member) -> Actor:
        found = await self.services.users.member_by_telegram_id(member.telegram_id)
        assert found is not None
        return member_actor(found.id, found.role)

    async def load_household(self, only: Sequence[str] | None = None) -> HouseholdIds:
        """The canonical household through the real services (members, location, rooms, plants)."""
        keys = only if only is not None else self.household_keys
        self.ids = await load_household(
            self.services, await self.admin_actor(), only=None if keys is None else set(keys)
        )
        await self._seed_computed_data()  # before the first event handler or job could compute it
        await self.settle()
        return self.ids

    async def _seed_computed_data(self) -> None:
        """Put the sun positions earlier worlds computed (see the cache above) into this world's database."""
        async with self.container.db.session() as session:
            locations = (
                await session.execute(
                    select(
                        LocationRow.id,
                        LocationRow.latitude,
                        LocationRow.longitude,
                        LocationRow.elevation_m,
                    )
                )
            ).all()
        if not locations or not cache_enabled() or not cache_dir().is_dir():
            return
        where = {(lat, lon, elev): loc_id for loc_id, lat, lon, elev in locations}
        stored = [(k, data) for k, data in _read_entries("sun") if (k[0], k[1], k[2]) in where]
        if not stored:
            return
        now = self.clock.now()
        async with self.container.db.transaction() as session:
            for k, data in stored:
                await session.execute(
                    sqlite_insert(SunPositionRow)
                    .values(
                        location_id=where[(k[0], k[1], k[2])],
                        year=k[3],
                        scheme=k[4],
                        model_version=k[5],
                        data=data,
                        created_at=now,
                    )
                    .on_conflict_do_nothing()
                )

    async def _keep_computed_data(self) -> None:
        """Save the sun positions this world computed that the cache does not have yet."""
        if not cache_enabled():
            return
        sun_key = (
            LocationRow.latitude,
            LocationRow.longitude,
            LocationRow.elevation_m,
            SunPositionRow.year,
            SunPositionRow.scheme,
            SunPositionRow.model_version,
        )
        try:
            async with self.container.db.session() as session:
                keys = (
                    await session.execute(
                        select(*sun_key).join(
                            LocationRow, LocationRow.id == SunPositionRow.location_id
                        )
                    )
                ).all()
                for row in keys:
                    key = list(row)
                    if _entry_path("sun", key).exists():
                        continue
                    stmt = (
                        select(SunPositionRow.data)
                        .join(LocationRow, LocationRow.id == SunPositionRow.location_id)
                        .where(
                            *(column == value for column, value in zip(sun_key, key, strict=True))
                        )
                    )
                    _write_entry("sun", key, (await session.execute(stmt.limit(1))).scalar_one())
        except (RuntimeError, OSError, SQLAlchemyError):
            return  # the database is already gone, or the folder is not writable: nothing to keep

    async def query(self, statement: Select[Any]) -> list[Any]:
        """Rows of a SELECT on the real database (tests read tables; no package is bypassed to write)."""
        async with self.container.db.session() as session:
            rows = list((await session.execute(statement)).scalars())
            session.expunge_all()  # the rows stay readable after the session closes
            return rows

    async def care_rows(self, plant_key: str, kind: CareKind | None = None) -> list[CareEventRow]:
        """Every care entry row of a plant, voided ones included, oldest first."""
        statement = select(CareEventRow).where(CareEventRow.plant_id == self.ids[plant_key])
        if kind is not None:
            statement = statement.where(CareEventRow.kind == kind)
        return await self.query(statement.order_by(CareEventRow.id))

    async def care_message_pages(
        self, member: Member, day: date | None = None
    ) -> list[RecordedMessage]:
        """The Telegram messages (pages) of the day's care message for a member, as they are now."""
        day = day or self.clock.now().astimezone(HOUSEHOLD_ZONE).date()
        store = self.container.get(NudgeStore)
        found: list[RecordedMessage] = []
        for nudge in await store.nudges_on(day, NudgeKind.care_message):
            for page in await store.pages(nudge.id):
                if page.chat_id == member.telegram_id:
                    found.append(member.current_by_id(page.message_id))
        return found

    async def care_messages(self, day: date | None = None) -> list[Nudge]:
        day = day or self.clock.now().astimezone(HOUSEHOLD_ZONE).date()
        return list(await self.container.get(NudgeStore).nudges_on(day, NudgeKind.care_message))

    # -- time ------------------------------------------------------------------------------------
    def local(self, day: date | int, hour: int = 0, minute: int = 0) -> datetime:
        """A household-local aware datetime; an int day is an offset in days from today (local)."""
        if isinstance(day, int):
            day = self.clock.now().astimezone(HOUSEHOLD_ZONE).date() + timedelta(days=day)
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=HOUSEHOLD_ZONE)

    async def tick(self) -> None:
        await self.app.tick(self.clock.now())
        await self.settle()

    async def _next_tick(self, after: datetime, *, fine: bool) -> datetime | None:
        """The earliest instant after `after` at which a registered job becomes due: scheduled times
        (household-local, so a clock-change day is right), the wake hints of EveryTick jobs and, with
        fine, every Interval boundary. Mirrors JobRunner.next_due, which cannot skip Interval slots."""
        household = self.container.get(Household)
        settings = await household.settings()
        zone = ZoneInfo(await household.time_zone())
        today = after.astimezone(zone).date()
        found: list[datetime] = []
        for job in self.container.jobs.list():
            schedule = job.schedule
            if isinstance(schedule, Interval):
                if fine:
                    found.append(
                        datetime.fromtimestamp(
                            (int(after.timestamp()) // schedule.seconds + 1) * schedule.seconds, UTC
                        )
                    )
            elif isinstance(schedule, EveryTick):
                hint = await job.wake(after) if job.wake is not None else None
                if hint is not None and hint > after:
                    found.append(hint)
            else:
                at = (
                    getattr(settings, schedule.at.name)
                    if isinstance(schedule.at, SettingRef)
                    else schedule.at
                )
                for offset in range(64):
                    day = today + timedelta(days=offset)
                    if isinstance(schedule, Weekly) and day.isoweekday() != schedule.weekday:
                        continue
                    if isinstance(schedule, Monthly) and day.day != min(
                        schedule.day, calendar.monthrange(day.year, day.month)[1]
                    ):
                        continue
                    instant = local_to_utc(day, at, zone)
                    if offset == 0 and job.after:
                        # a job that runs after another and has not started yet is waiting for it: the job
                        # runner tries it again at due + JOB_ORDER_WAIT, so that is a wake time
                        retry = instant + JOB_ORDER_WAIT
                        started = await self.query(
                            select(JobRunRow).where(JobRunRow.run_key == f"{job.name}:{day}")
                        )
                        if retry > after and not started:
                            found.append(retry)
                    if instant > after:
                        found.append(instant)
                        break
        return min(found) if found else None

    async def advance_to(
        self, when: datetime, *, exact: bool | None = None, fine: bool = False
    ) -> None:
        """Move the clock to when (naive means household-local), ticking at every time a registered job
        becomes due on the way (the scheduler tick: heartbeat, outbox, due jobs) and settling after each
        tick. Never sleeps in real time.

        Interval jobs (polling jobs of 10 minutes to 3 hours) run on the ticks that happen anyway; with
        fine=True there is also a tick at every Interval boundary. With exact=False (the default while the
        household has no plants: nothing can depend on the minute) every local day before the target's is
        skipped (no job has anything to do for an empty household, and each day's jobs cost about a
        third of a second) and the due times of the target's day are merged into one tick at the last of
        them; exact=True ticks at each due time, exact=None chooses."""
        target = (when if when.tzinfo else when.replace(tzinfo=HOUSEHOLD_ZONE)).astimezone(UTC)
        if target < self.clock.now():
            raise HarnessError(f"cannot go back in time: {target} is before {self.clock.now()}")
        zone = ZoneInfo(await self.container.get(Household).time_zone())
        last_tick: datetime | None = None
        while True:
            due = await self._next_tick(self.clock.now(), fine=fine)
            if due is None or due > target:
                break
            merge = not await self.container.get(Inventory).plants() if exact is None else not exact
            target_day = target.astimezone(zone).date()
            if merge and due.astimezone(zone).date() < target_day:
                self.clock.set(local_to_utc(target_day, time(0, 0), zone))  # skip the idle days
                continue
            while merge:
                later = await self._next_tick(due, fine=fine)
                if (
                    later is None
                    or later > target
                    or later.astimezone(zone).date() != due.astimezone(zone).date()
                ):
                    break
                due = later
            self.clock.set(due)
            await self.tick()
            last_tick = due
        if self.clock.now() < target:
            self.clock.set(target)
        if last_tick != target:
            await self.tick()

    async def advance_by(self, delta: timedelta) -> None:
        await self.advance_to(self.clock.now() + delta)

    # -- the pipeline ------------------------------------------------------------------------------
    async def _handle_updates(self, together: bool = False) -> int:
        bot, dispatcher = self.container.bot, self.container.dispatcher
        from aiogram.methods import GetUpdates

        handled = 0
        while self.session.pending_updates():
            updates = await bot(GetUpdates(limit=100, timeout=0))
            if together:
                # as the polling loop does: every update of one response is in its handler at once
                tasks = [asyncio.ensure_future(dispatcher.feed_update(bot, u)) for u in updates]
                await asyncio.sleep(0.05)  # real time: all of them are in before the first drain
                await self._with_bot_drain(asyncio.gather(*tasks))
                handled += len(updates)
                continue
            for update in updates:
                await self._with_bot_drain(dispatcher.feed_update(bot, update))
                handled += 1
        return handled

    async def settle(self, *, together: bool = False) -> None:
        """Drain the outbox, fetch and handle every queued update, drain the bot's buffers, until quiet.
        Updates are fed to the dispatcher one at a time, each handled and drained before the next. With
        together=True every update fetched in one go is handed over at once instead, the way the polling
        loop receives them in one getUpdates response: needed where parts of one thing must meet in the
        handlers (an album's photos, three taps in one second). Send_album does this itself."""
        for _ in range(6):
            await self._drain_events_and_bot()
            handled = await self._handle_updates(together)
            await self._drain_events_and_bot()
            if not handled and not self.session.pending_updates():
                break

    async def _drain_events_and_bot(self) -> None:
        """Dispatch the outbox while flushing the bot: a handler that waits for a render (one whose
        coalescing window is still open) only ends when the bot is drained meanwhile."""
        await self._with_bot_drain(self.app.drain_events())
        await self.container.get(BotDrain).drain()

    async def _with_bot_drain(self, work: Awaitable[Any]) -> None:
        """Await work while draining the bot: a handler that waits for a render whose coalescing window is
        still open only ends when the bot is drained meanwhile."""
        drain = self.container.get(BotDrain)
        task = asyncio.ensure_future(work)
        spins = 0
        while not task.done():
            await drain.drain()
            spins += 1
            await asyncio.sleep(0 if spins < 50 else 0.001)
        await task

    # -- restart ---------------------------------------------------------------------------------
    async def restart(self, *, crash: bool = False, at: datetime | None = None) -> App:
        """Stop the app through its shutdown path (or, crash, drop it: no shutdown hooks) and start a new
        one on the same data directory, clock and transport. With at, the clock is set to it while the app
        is down (naive means household-local). The new app does what the scheduler loop does on start:
        one tick at once, so a job that was due while it was down runs now. Events still in the outbox are
        replayed during the start; a render wait they meet moves the clock on (see _while_moving_the_clock)."""
        old = self.app
        if crash:
            await self._kill(old)
            self.apps.remove(old)
        else:
            await old.stop()
            self.apps.remove(old)
        if at is not None:
            target = (at if at.tzinfo else at.replace(tzinfo=HOUSEHOLD_ZONE)).astimezone(UTC)
            if target < self.clock.now():
                raise HarnessError(f"cannot go back in time: {target} is before {self.clock.now()}")
            self.clock.set(target)
        self._baseline_tasks = set(asyncio.all_tasks())
        app = self._build()
        await self._while_moving_the_clock(app, self._start_app(app))
        # the real scheduler loop moves on from a job still running after the foreground budget, and a test
        # may hold a job on purpose until the restart returns (test_p crash half-way): this one tick keeps
        # the budget
        vars(job_runner_module)["JOB_FOREGROUND_BUDGET_S"] = self._saved_budget
        try:
            await self.tick()
        finally:
            vars(job_runner_module)["JOB_FOREGROUND_BUDGET_S"] = None
        return app

    @staticmethod
    async def _start_app(app: App) -> None:
        await app.prepare()
        await app.start(polling=False, scheduler=False, web=False)
        # Events are dispatched only when the harness drains (settle, tick), never by the background task a
        # commit wakes: that task runs between the steps of whatever committed, so which handler ran before
        # which step (and so how many intermediate edits a message got) depended on the timing of the
        # sqlite threads. The event bus has this switch for it.
        app.container.events.enable_wake(False)

    async def _while_moving_the_clock(self, app: App, work: Awaitable[None]) -> None:
        """Await the start of a new app. It replays the outbox while it starts, and a handler that edits a
        message waits for its render window, which on the manual clock ends only when the clock moves. So
        while the start is waiting, drain the app's bot and move the clock to the end of the nearest short
        wait (at most STARTUP_WAIT_MAX away: a wait of hours is not the start's). The clock moves only to
        the end of a wait, never by a fixed step, so a start that waits for nothing leaves the clock alone."""
        task = asyncio.ensure_future(work)
        deadline = asyncio.get_running_loop().time() + STARTUP_DEADLINE_S
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=0.02)
                if done:
                    break
                if asyncio.get_running_loop().time() > deadline:
                    raise HarnessError(f"the app did not finish starting in {STARTUP_DEADLINE_S} s")
                if app.container.has(BotDrain):
                    await app.container.get(BotDrain).drain()
                now = self.clock.now()
                waits = [t for t, _, f in self.clock._sleepers if not f.done() and t > now]
                if waits and min(waits) - now <= STARTUP_WAIT_MAX:
                    self.clock.set(min(waits))
            await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    # -- Mini App --------------------------------------------------------------------------------
    def miniapp(self, member: Member) -> MiniApp:
        client = MiniApp(
            transport=httpx.ASGITransport(app=self.app.asgi, client=("127.0.0.1", 50000)),
            base_url="http://app.test",
            auth=_TmaAuth(self, member),
        )
        self._clients.append(client)
        return client

    # -- checks ----------------------------------------------------------------------------------
    def chats_called(self) -> set[int]:
        """The chat IDs of every recorded Telegram call that has one."""
        chats = (getattr(call, "chat_id", None) for call in self.session.calls)
        return {int(chat) for chat in chats if chat is not None}

    def assert_private_only(self) -> None:
        self.session.assert_private_only()

    def assert_callbacks_answered_once(self) -> None:
        for update in self.issued:
            assert update.callback_query is not None
            answers = self.session.callback_answers(update.callback_query.id)
            assert len(answers) >= 1, f"callback {update.update_id} was not answered"

    def traffic(self) -> list[tuple[str, int | None, str]]:
        """Every recorded Telegram call except polling, as (method, chat_id, text), for run-to-run comparison."""
        out: list[tuple[str, int | None, str]] = []
        for call in self.session.calls:
            name = type(call).__name__
            if name == "GetUpdates":
                continue
            text = getattr(call, "text", None) or getattr(call, "caption", None) or ""
            out.append((name, getattr(call, "chat_id", None), str(text)))
        return out


@asynccontextmanager
async def start_harness(
    tmp_path: Path,
    *,
    switches: Mapping[str, str] | None = None,
    household: Sequence[str] | None = None,
    start: datetime = START,
    load: bool = True,
    meta_api_key: str | None = None,
) -> AsyncIterator[Harness]:
    """Build, start and (by default) load the household; stop everything on exit."""
    harness = Harness(
        tmp_path, resolve_switches(switches), ManualClock(start), household, meta_api_key
    )
    await harness.start()
    try:
        if load:
            await harness.load_household()
        yield harness
        harness.assert_private_only()
    finally:
        await harness.close()


__all__ = [
    "ALEX_ID",
    "ANNA_ID",
    "Awaitable",
    "Harness",
    "HarnessError",
    "Member",
    "MiniApp",
    "resolve_switches",
    "start_harness",
]
