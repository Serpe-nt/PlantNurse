"""Every core screen, flow step and insights screen drawn for a Ukrainian reader.

The sweep looks for Latin letters: a Ukrainian screen may carry names, a model id or "OK" and nothing else.
Texts that the fakes mark with "[uk] " were asked for in Ukrainian and are written by another package, so
they are skipped (the mark itself shows the call carried the reader's language).
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.bot.flows.members import MemberRemoveParams, RemoveStep
from plantnurse.bot.flows.settings import TimeParams
from plantnurse.bot.insights.art_settings import ArtParams, Confirm
from plantnurse.bot.insights.callbacks import VoidKind
from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.bot.insights.help import HelpParams, HelpTopic
from plantnurse.bot.insights.history import VoidParams
from plantnurse.bot.insights.stats import Period, StatsParams
from plantnurse.domain.actor import member_actor
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.bot_framework import (
    NoParams,
    PagedPlantParams,
    PlantParams,
    RoomParams,
    ScreenParams,
)
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    Language,
    ReadingLevel,
    Role,
    Route,
    TaskKind,
)
from plantnurse.domain.ids import MemberId, PlantId, RoomId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.conftest import ADMIN, HELPER, Harness
from tests.bot.flows.setup.conftest import BERLIN, BERLIN_CT, weather
from tests.bot.insights.conftest import open_screen, prime_render, say
from tests.bot.insights.scenes import record_call, report, script_report
from tests.bot.snapshots.scenes import arrange_bright, code

UK = "[uk] "
CORE = [
    "flows",
    "insights",
]  # the sub-packages this task owns; plants, nudges and chat have their own
# What a Ukrainian screen may still spell in Latin besides names: a unit, a button, an id.
ALLOWED = ("Pl@ntNet", "PlantNurse", "OK", "English", "Anthropic", "Open-Meteo", "Meta")
MODEL_ID = re.compile(r"claude-[a-z0-9.-]+|/[a-z_]+")  # a model id, a /command
TAGS = re.compile(r"<[^>]+>")
LATIN = re.compile(r"[A-Za-z]+")


async def members_in_ukrainian(h: Harness, *telegram_ids: int) -> None:
    users = h.world.services.users
    for telegram_id in telegram_ids:
        member = await users.member_by_telegram_id(telegram_id)
        assert member is not None
        await users.set_language(member_actor(member.id, member.role), Language.uk)


async def names_in(h: Harness) -> set[str]:
    """The names a Ukrainian screen shows as they are: plants, species, rooms, members, places, credits."""
    s = h.world.services
    found = {p.nickname for p in await s.inventory.plants()}
    found |= {p.species_name for p in await s.inventory.plants() if p.species_name}
    found |= {r.name for r in await s.inventory.rooms()}
    found |= {m.display_name for m in await s.users.members()}
    found |= {"Berlin", "Germany", "Connecticut", "United States", "Test room", "Plant"}
    found |= {a for a in h.app.container.get(Weather).attributions()}
    # texts the art package writes in English (its disclosure and the notes of its pictures)
    found.add(await h.app.container.get(ArtLibrary).disclosure() or "")
    return {n for n in found if n}


def leaks(text: str, names: set[str]) -> list[str]:
    """The Latin words left in a text once names and allowed words are taken out."""
    plain = html.unescape(TAGS.sub("", text))
    left: list[str] = []
    for line in plain.split("\n"):
        if UK in line:
            continue
        for name in sorted(names | set(ALLOWED), key=len, reverse=True):
            line = line.replace(name, " ")
        line = MODEL_ID.sub(" ", line)
        left += LATIN.findall(line)
    return left


def sweep(h: Harness, user: int, names: set[str]) -> list[str]:
    message = h.screen(user)
    words = leaks(message.text, names)
    for row in message.rows:
        for button in row:
            words += leaks(button.text, names)
    return words


async def settle(h: Harness) -> None:
    h.clock.advance(timedelta(seconds=2))
    await h.pump()


async def press(h: Harness, user: int, index: int) -> None:
    """Tap the index-th button on the member's screen: a Ukrainian walk cannot tap by English label."""
    button = [b for row in h.screen(user).rows for b in row][index]
    assert button.callback_data is not None, button.text
    h.session.callback(user, h.screen(user).message_id, button.callback_data)
    await settle(h)


@pytest.fixture
async def uk(make_harness: Callable[..., Any]) -> Harness:
    h: Harness = await make_harness(
        subpackages=CORE, meta_api_key="test-key-not-real", miniapp_url="https://app.example.test/"
    )
    await members_in_ukrainian(h, ADMIN, HELPER)
    return h


async def test_every_core_screen_is_in_ukrainian(uk: Harness) -> None:
    h = uk
    s = h.world.services
    await prime_render(h, 1, 6, 12, room_id=3)
    await arrange_bright(h)
    names = await names_in(h)
    care = s.care
    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    await care.log_care(anna, PlantId(6), CareInput(kind=CareKind.water))
    h.clock.advance(timedelta(minutes=5))
    reading = await care.record_reading(
        anna, PlantId(6), ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
    )
    await h.make_due("monstera", TaskKind.water, days_late=1)
    await record_call(h, Route.chat, input_tokens=700, cache_read=300, plant_id=12)
    marked = report(h).model_copy(update={"headline": UK + "headline"})
    rooms = await s.inventory.rooms()
    screens: list[tuple[str, ScreenParams]] = [
        ("home", NoParams()),
        ("today", NoParams()),
        ("plants", NoParams()),
        ("rooms", NoParams()),
        ("room", RoomParams(room_id=rooms[0].id)),
        ("plant_card", PlantParams(plant_id=PlantId(1))),
        ("plant_card", PlantParams(plant_id=PlantId(6))),
        ("settings", NoParams()),
        ("settings_city", NoParams()),
        ("settings_times", NoParams()),
        ("settings_time", TimeParams()),
        ("settings_days", NoParams()),
        ("settings_quiet", NoParams()),
        ("settings_plantnet", NoParams()),
        ("members", NoParams()),
        ("member_remove", MemberRemoveParams(member_id=h.ids["anna"])),
        ("member_remove", MemberRemoveParams(member_id=h.ids["anna"], step=RemoveStep.chats)),
        ("my_nudges", NoParams()),
        ("language", NoParams()),
        ("help", NoParams()),
        *[("help_topic", HelpParams(topic=HelpTopic.tour, page=i)) for i in range(3)],
        *[
            ("help_topic", HelpParams(topic=t))
            for t in (HelpTopic.icons, HelpTopic.soil, HelpTopic.data)
        ],
        ("health_report", ReportParams()),
        ("light", PlantParams(plant_id=PlantId(1))),
        ("room_map", RoomParams(room_id=RoomId(3))),
        ("history", PagedPlantParams(plant_id=PlantId(6))),
        (
            "history_void",
            VoidParams(
                kind=VoidKind.reading, entry_id=int(reading.reading.id), plant_id=PlantId(6)
            ),
        ),
        ("stats", StatsParams()),
        ("stats", StatsParams(period=Period.last)),
        ("spend_alert", NoParams()),
        ("art_settings", ArtParams()),
        ("art_settings", ArtParams(confirm=Confirm.generate)),
        ("wrong_profile", PlantParams(plant_id=PlantId(1))),
        ("city_pick", NoParams()),
        ("welcome_tour", NoParams()),
    ]
    found: dict[str, list[str]] = {}
    for index, (name, params) in enumerate(screens):
        if name == "health_report" and index % 2 == 0:
            script_report(h, marked)
        await open_screen(h, ADMIN, code(h, name), params)
        words = sweep(h, ADMIN, names)
        if words:
            found[f"{index}:{name}"] = words
    assert not found, found


async def test_the_report_and_its_empty_state_are_in_ukrainian(uk: Harness) -> None:
    h = uk
    names = await names_in(h)
    script_report(h, None)
    await open_screen(h, ADMIN, code(h, "health_report"), ReportParams())
    assert "Звіт про здоровʼя" in h.screen(ADMIN).text and not sweep(h, ADMIN, names)
    marked = report(h).model_copy(update={"headline": UK + "x"})
    script_report(h, marked)
    await open_screen(h, ADMIN, code(h, "health_report"), ReportParams())
    text = h.screen(ADMIN).text
    assert (
        "Listopad" not in text and "листопад 2026" in text
    )  # the month in Ukrainian, as nominative
    assert not sweep(h, ADMIN, names)


async def test_the_welcome_flow_and_the_setup_flows_are_in_ukrainian(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=CORE, household=False)
    admin = await h.world.admin()
    await h.world.services.users.set_language(admin, Language.uk)
    weather(h).arrange.geocoder([BERLIN, BERLIN_CT])
    names = {"Berlin", "Germany", "Connecticut", "United States"}
    steps: list[str] = []

    def check(step: str) -> None:
        words = sweep(h, ADMIN, names)
        if words:
            steps.append(f"{step}: {words}")

    await say(h, ADMIN, "/start")
    check("welcome")
    await press(h, ADMIN, 0)  # start
    check("city")
    await press(h, ADMIN, 0)  # enter my city
    check("city, asking")
    await say(h, ADMIN, "Berlin")
    check("city, which one")
    await press(h, ADMIN, 0)  # the first place
    check("city, confirm")
    await press(h, ADMIN, 0)  # yes, use it
    check("room")
    await press(h, ADMIN, 0)  # add a room
    check("room, name")
    await press(h, ADMIN, 0)  # the first preset name
    check("room, where")
    await press(h, ADMIN, 0)  # indoor
    check("room, compass")
    await press(h, ADMIN, 4)  # south
    check("room, window")
    await press(h, ADMIN, 2)  # large
    check("room, outside")
    await press(h, ADMIN, 0)  # open sky
    check("plant")
    await press(h, ADMIN, 0)
    check("household")
    await press(h, ADMIN, 0)  # invite
    check("invite link made")
    await say(h, ADMIN, "/home")
    check("home")
    assert not steps, steps


async def test_the_uk_mark_reaches_the_engine_the_care_advisor_and_render(uk: Harness) -> None:
    h = uk
    await prime_render(h, 1, 6, 12, room_id=3)
    await arrange_bright(h)
    calls: list[tuple[str, Language]] = []
    render = h.app.container.get(__import__("plantnurse.domain.render", fromlist=["Render"]).Render)
    for method in ("plant_card", "room_map", "sun_chart", "health_timeline"):
        original = getattr(render, method)

        async def spy(*a: Any, _m: str = method, _o: Any = original, **kw: Any) -> Any:
            calls.append((_m, kw.get("lang", Language.en)))
            return await _o(*a, **kw)

        setattr(render, method, spy)
    await open_screen(h, ADMIN, code(h, "plant_card"), PlantParams(plant_id=PlantId(1)))
    card = h.screen(ADMIN).text
    await open_screen(h, ADMIN, code(h, "light"), PlantParams(plant_id=PlantId(1)))
    await open_screen(h, ADMIN, code(h, "history"), PagedPlantParams(plant_id=PlantId(1)))
    await open_screen(h, ADMIN, code(h, "room_map"), RoomParams(room_id=RoomId(3)))
    await open_screen(h, ADMIN, code(h, "today"), NoParams())
    assert UK in card  # the care advisor's and the engine's texts were asked for in Ukrainian
    assert {m for m, lang in calls if lang is Language.uk} >= {
        "plant_card",
        "sun_chart",
        "room_map",
    }
    assert not [c for c in calls if c[1] is Language.en]


async def test_a_second_member_sees_their_own_language_in_the_same_household(
    make_harness: Callable[..., Any],
) -> None:
    h: Harness = await make_harness(subpackages=CORE)
    await members_in_ukrainian(h, ADMIN)  # the helper stays English
    for user in (ADMIN, HELPER):
        await say(h, user, "/home")
        await open_screen(h, user, code(h, "my_nudges"), NoParams())
    assert "Мої нагадування" in h.screen(ADMIN).text
    assert "My nudges" in h.screen(HELPER).text and "Мої" not in h.screen(HELPER).text
    await open_screen(h, ADMIN, code(h, "today"), NoParams())
    await open_screen(h, HELPER, code(h, "today"), NoParams())
    assert "Сьогодні" in h.screen(ADMIN).text and "Today" in h.screen(HELPER).text
    # the same plant, one shared state: the helper logs a watering, both copies show it in their own words
    await h.world.services.care.log_care(
        member_actor(MemberId(h.ids["anna"]), Role.helper),
        PlantId(6),
        CareInput(kind=CareKind.water),
    )
    await open_screen(h, ADMIN, code(h, "history"), PagedPlantParams(plant_id=PlantId(6)))
    await open_screen(h, HELPER, code(h, "history"), PagedPlantParams(plant_id=PlantId(6)))
    assert "Полито" in h.screen(ADMIN).text and "Watered" in h.screen(HELPER).text


def test_the_ukrainian_catalogs_use_the_right_apostrophe_and_plurals() -> None:
    from plantnurse.bot.flows.copy import COPY as FLOWS
    from plantnurse.bot.insights.copy import COPY as INSIGHTS
    from plantnurse.bot.screens.copy import COPY as SCREENS
    from plantnurse.bot.ui.copy import COPY as UI

    assert SCREENS.n(Language.uk, "plants.count", 1).startswith("1 ")
    plural = [SCREENS.n(Language.uk, "days.count", n) for n in (1, 2, 5, 11, 21, 22, 25)]
    assert plural == ["1 день", "2 дні", "5 днів", "11 днів", "21 день", "22 дні", "25 днів"]
    assert INSIGHTS.n(Language.uk, "calls", 3) == "3 виклики"
    for catalog in (FLOWS, INSIGHTS, SCREENS, UI):
        assert catalog.keys()  # imports clean: the catalog refuses a wrong apostrophe at import
