"""One walk through the screens the insights task owns, captured as text and keyboard."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from plantnurse.bot.insights.art_settings import ArtParams, Confirm
from plantnurse.bot.insights.health_report import ReportParams
from plantnurse.bot.insights.help import HelpParams, HelpTopic
from plantnurse.bot.insights.stats import Period, StatsParams
from plantnurse.bot.registry import registry_of
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import NoParams, PagedPlantParams, PlantParams
from plantnurse.domain.care_advisor import SpotOption
from plantnurse.domain.enums import (
    BestSpotOutcome,
    CareKind,
    CheckKind,
    LightBand,
    ReadingLevel,
    Role,
    Route,
    UnavailableReason,
    Wall,
)
from plantnurse.domain.ids import ArtAssetId, MemberId, PlantId
from plantnurse.domain.light_weather import RoomFrame, WindowFrame
from plantnurse.domain.services import CareInput, ReadingInput
from tests.bot.insights.conftest import ADMIN, Harness, open_screen, prime_render, say
from tests.bot.insights.scenes import (
    advice,
    place,
    record_call,
    report,
    script_best_spot,
    script_report,
    stepped,
)


@dataclass(frozen=True)
class Shot:
    title: str
    text: str
    keyboard: tuple[str, ...]
    photo: bool
    pushed: bool = False  # a message the bot sends by itself, or an edit of one: no Home row


def describe(b: Any) -> str:
    kind = "callback" if b.callback_data else "url" if b.url else "webapp" if b.web_app else "none"
    return f"{b.text} | {kind} | style={b.style} | disabled={'yes' if b.disabled is not None else 'no'}"


def shoot(h: Harness, title: str, user: int = ADMIN, *, pushed: bool = False) -> Shot:
    message = h.screen(user)
    rows = tuple(" ; ".join(describe(b) for b in row) for row in message.rows)
    return Shot(title, message.text, rows, message.photo, pushed)


def render_shots(shots: list[Shot]) -> str:
    out: list[str] = []
    for s in shots:
        mark = (" [photo]" if s.photo else "") + (" [pushed]" if s.pushed else "")
        out += [f"=== {s.title}{mark}", s.text, "--- keyboard"]
        out += list(s.keyboard) or ["(none)"]
        out.append("")
    return "\n".join(out)


def code(h: Harness, name: str) -> str:
    screen = registry_of(h.app.container).screen(name)
    assert screen is not None, name
    return screen.code


async def arrange_bright(h: Harness) -> None:
    """Light for three plants, so each Light screen's figures agree with the advice it is shown with."""
    arrange = h.light.arrange
    await arrange.set_location(52.52, 13.41, 34.0, "Europe/Berlin")
    room = await arrange.room(
        RoomFrame(width_m=3.0, depth_m=4.0, height_m=2.5, rotation_deg=0.0),
        [WindowFrame(wall=Wall.A, offset_m=1.0, width_m=1.2, height_m=1.4, sill_m=0.9)],
    )
    for key, dli in (("monstera", 8.0), ("orchid", 0.8), ("pothos_reservoir", 1.0)):
        await arrange.plant(
            room, 1.5, 2.0, 0.6, plant_id=PlantId(h.ids[key]), monthly_dli=[dli] * 12
        )
    await arrange.weather_ready()


async def walk(h: Harness) -> list[Shot]:
    """Every screen of T50 in the states its snapshots need; the harness has a Meta key."""
    shots: list[Shot] = []

    async def at(title: str, name: str, params: Any, user: int = ADMIN) -> None:
        await open_screen(h, user, code(h, name), params)
        shots.append(shoot(h, title, user))

    await prime_render(h, 1, 6, 12, room_id=3)
    await arrange_bright(h)
    await say(h, ADMIN, "/home")
    shots.append(shoot(h, "home"))
    await at("report: none yet", "health_report", ReportParams())
    script_report(h, report(h))
    await say(h, ADMIN, "/home")
    shots.append(shoot(h, "home with the report badge"))
    await at("report", "health_report", ReportParams())
    await at("help", "help", NoParams())
    for index in range(3):
        await at(
            f"help: tour {index + 1}", "help_topic", HelpParams(topic=HelpTopic.tour, page=index)
        )
    for topic in (HelpTopic.icons, HelpTopic.soil, HelpTopic.data):
        await at(f"help: {topic.value}", "help_topic", HelpParams(topic=topic))
    for _ in range(25):
        await record_call(h, Route.chat, input_tokens=700, cache_read=300, plant_id=12)
    await at("stats: this month", "stats", StatsParams())
    await at("stats: last month", "stats", StatsParams(period=Period.last))
    light = PlantParams(plant_id=PlantId(1))
    script_best_spot(h, advice(1, BestSpotOutcome.fine, "This spot suits it.", band=LightBand.good))
    await at("light: a good spot", "light", light)
    half = place("Living room: about a metre back from the south window", LightBand.good, 8.0)
    sill = place("Living room: on the sill of the south window", LightBand.very_bright, 20.0)
    script_best_spot(
        h,
        advice(
            1,
            BestSpotOutcome.move,
            "Better spots for this plant:",
            (SpotOption(place=sill, step=stepped(half)),),
            warning="From March this spot gets strong direct sun; move it back from the window before then.",
        ),
    )
    await at("light: a stepped move", "light", light)
    script_best_spot(
        h,
        advice(
            h.ids["orchid"],
            BestSpotOutcome.no_adequate_spot,
            "No spot in your home is bright enough for this plant.",
            band=LightBand.too_dark,
        ),
    )
    await at("light: no adequate spot", "light", PlantParams(plant_id=PlantId(h.ids["orchid"])))
    script_best_spot(
        h,
        advice(
            h.ids["pothos_reservoir"],
            BestSpotOutcome.compare_only,
            "This is the brightest spot you have.",
            (SpotOption(place=place("Bedroom: right by the east window", None, 5.0), step=None),),
        ),
    )
    await at(
        "light: dark months", "light", PlantParams(plant_id=PlantId(h.ids["pothos_reservoir"]))
    )
    script_best_spot(
        h,
        advice(
            h.ids["fern"],
            BestSpotOutcome.not_available,
            "Light advice is not available yet.",
            reason=UnavailableReason.no_location,
            band=None,
        ),
    )
    await at("light: no city", "light", PlantParams(plant_id=PlantId(h.ids["fern"])))
    care = h.world.services.care
    anna = member_actor(MemberId(h.ids["anna"]), Role.helper)
    await care.log_care(anna, PlantId(6), CareInput(kind=CareKind.water))
    h.clock.advance(timedelta(minutes=5))
    await care.record_reading(
        anna, PlantId(6), ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
    )
    await at("history", "history", PagedPlantParams(plant_id=PlantId(6)))
    await h.tap_and_pump(ADMIN, "Void: Soil check")
    shots.append(shoot(h, "history: void confirmation"))
    await h.tap_and_pump(ADMIN, "Void entry")
    shots.append(shoot(h, "history: after the void"))
    await at("art: nothing waiting", "art_settings", ArtParams())
    await h.tap_and_pump(ADMIN, "Generate missing")
    shots.append(shoot(h, "art: generate confirmation"))
    await h.tap_and_pump(ADMIN, "Yes, spend the credit")
    await at("art: one waiting", "art_settings", ArtParams())
    pending = await h.app.container.get(
        __import__("plantnurse.domain.art", fromlist=["ArtLibrary"]).ArtLibrary
    ).pending()
    await at(
        "art: regenerate confirmation",
        "art_settings",
        ArtParams(
            confirm=Confirm.regenerate, asset_id=int(ArtAssetId(int(pending[0].asset.asset_id)))
        ),
    )
    await at("spend alert", "spend_alert", NoParams())
    await care.record_reading(
        anna, PlantId(1), ReadingInput(check_kind=CheckKind.top_2cm, level=ReadingLevel.dry)
    )
    await at("card: intake question first", "plant_card", PlantParams(plant_id=PlantId(1)))
    await at("card with its evidence", "plant_card", PlantParams(plant_id=PlantId(1)))
    await at("settings", "settings", NoParams())
    await at("plants", "plants", NoParams())
    await at("today", "today", NoParams())
    return shots


def words_of(shots: list[Shot], *, skip: tuple[str, ...] = ("stats",)) -> list[str]:
    """Every user-facing string of the shots, as lowercase words (the stats screens are exempt)."""
    out: list[str] = []
    for s in shots:
        if s.title.startswith(skip):
            continue
        out += re.findall(r"[a-z]+", " ".join([s.text, *s.keyboard]).lower())
    return out


class Walk:
    """Drives the bot as a member would and keeps a snapshot of the screen after each step."""

    def __init__(self, h: Harness, shots: list[Shot] | None = None) -> None:
        self.h = h
        self.shots: list[Shot] = shots if shots is not None else []

    def shot(self, title: str, user: int = ADMIN, *, pushed: bool = False) -> None:
        self.shots.append(shoot(self.h, title, user, pushed=pushed))

    async def settle(self) -> None:
        self.h.clock.advance(timedelta(seconds=2))  # past the callback throttle
        await self.h.pump()

    async def tap(
        self, label: str, title: str | None = None, user: int = ADMIN, *, pushed: bool = False
    ) -> None:
        self.h.tap(user, label)
        await self.settle()
        if title:
            self.shot(title, user, pushed=pushed)

    async def tap_exact(self, label: str, title: str | None = None, user: int = ADMIN) -> None:
        found = [b for b in self.h.buttons(user) if b.text == label]
        assert found, f"no button {label!r} on {[b.text for b in self.h.buttons(user)]}"
        assert found[0].callback_data is not None
        self.h.session.callback(user, self.h.screen(user).message_id, found[0].callback_data)
        await self.settle()
        if title:
            self.shot(title, user)

    async def say(self, text: str, title: str | None = None, user: int = ADMIN) -> None:
        self.h.session.text(user, text)
        await self.settle()
        if title:
            self.shot(title, user)

    async def open(
        self, name: str, params: Any, title: str | None = None, user: int = ADMIN
    ) -> None:
        await open_screen(self.h, user, code(self.h, name), params)
        if title:
            self.shot(title, user)

    async def leave(self, user: int = ADMIN) -> None:
        """Out of a flow: Cancel when the screen has it."""
        if any("Cancel" in b.text for b in self.h.buttons(user)):
            await self.tap("Cancel", user=user)

    async def home(self, user: int = ADMIN) -> None:
        await self.say("/home", user=user)
