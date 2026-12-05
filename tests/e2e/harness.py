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
import re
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

import plantnurse.app as app_module
from plantnurse.app import App, build_app
from plantnurse.clock import ManualClock, local_to_utc
from plantnurse.config import DEFAULTS, Settings
from plantnurse.container import EveryTick, Interval, Monthly, SettingRef, Weekly
from plantnurse.db.models.services import CareEventRow
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.ai import (
    Chat,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    SpeciesKnowledge,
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
from plantnurse.logging import configure_logging
from tests.fakes.ai_routes import build_fake_ai
from tests.fakes.art import FakeArtLibrary
from tests.fakes.claude_client import Answer, FakeClaudeClient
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
TAP_GAP = timedelta(seconds=DEFAULTS.callback_throttle.total_seconds() + 0.5)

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
        if caption:
            self.sent_texts.append(caption)
        updates = self._h.session.album(self.telegram_id, n, caption=caption)
        self.last_update = updates[-1]
        await self._h.settle()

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
    ) -> None:
        self.data_root = data_root
        self.switches = switches
        self.clock = clock
        self.household_keys = household
        self.session = RecordingSession(clock)
        self.claude = FakeClaudeClient()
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
        self.weather.router.start()
        self._baseline_tasks = set(asyncio.all_tasks())
        app = self._build()
        await app.prepare()
        await app.start(polling=False, scheduler=False, web=False)

    async def close(self) -> None:
        for client in self._clients:
            await client.aclose()
        for app in self.apps:
            await app.stop()
        self.weather.router.stop()
        self._restore_logs()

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
        await self.settle()
        return self.ids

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
    async def _handle_updates(self) -> int:
        bot, dispatcher = self.container.bot, self.container.dispatcher
        from aiogram.methods import GetUpdates

        handled = 0
        while self.session.pending_updates():
            for update in await bot(GetUpdates(limit=100, timeout=0)):
                await self._with_bot_drain(dispatcher.feed_update(bot, update))
                handled += 1
        return handled

    async def settle(self) -> None:
        """Drain the outbox, fetch and handle every queued update, drain the bot's buffers, until quiet."""
        for _ in range(6):
            await self._drain_events_and_bot()
            handled = await self._handle_updates()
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
        one tick at once, so a job that was due while it was down runs now."""
        old = self.app
        if crash:
            for task in asyncio.all_tasks() - self._baseline_tasks - {asyncio.current_task()}:
                task.cancel()
            await asyncio.sleep(0)
            await old.container.db.close()  # the file handles a killed process would release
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
        await app.prepare()
        await app.start(polling=False, scheduler=False, web=False)
        await self.tick()
        return app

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
) -> AsyncIterator[Harness]:
    """Build, start and (by default) load the household; stop everything on exit."""
    harness = Harness(tmp_path, resolve_switches(switches), ManualClock(start), household)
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
