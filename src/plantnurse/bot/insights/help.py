"""Help: a guided tour, what the icons mean, how to check soil, and where your data goes."""

from __future__ import annotations

from enum import StrEnum

from plantnurse.bot.insights.constants import TOUR_STEPS
from plantnurse.bot.insights.images import art_photo
from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import (
    ARCHIVED_MARK,
    CALIBRATING_MARK,
    LIGHT_MARK,
    LIGHT_WORD,
    LOCK_MARK,
    NEW_MARK,
    SCORCH_MARK,
    STATUS_MARK,
    STATUS_WORD,
    SUGGESTION_MARK,
    TASK_MARK,
    TASK_WORD,
)
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    NoParams,
    Screen,
    ScreenContext,
    ScreenParams,
    View,
)
from plantnurse.domain.enums import GrowingMedium, TaskKind

# (art name, title, body) of the three tour screens; the art keys are ui:tour.<name> (art.md).
TOUR: tuple[tuple[str, str, str], ...] = (
    (
        "about",
        "Welcome to PlantNurse",
        "I help your household keep its plants alive. I know each plant's room, its light and its "
        "care history, and I tell you what needs doing today.",
    ),
    (
        "messages",
        "Care messages",
        "A care message lists what is due. Tap an item to log it, or tell me what you saw. If "
        "someone else already did it, you will see who and when, and you can still say you did it too.",
    ),
    (
        "switches",
        "You decide what I send",
        "I write only when something needs doing. In My nudges you choose whether you get care "
        "messages, and whether urgent alerts such as frost reach you.",
    ),
)
MEDIUM_NAME = {
    GrowingMedium.soil: "Potting mix",
    GrowingMedium.bark: "Bark",
    GrowingMedium.clay_pebbles_reservoir: "Clay pebbles with a reservoir",
    GrowingMedium.water_culture: "Water culture",
}
DATA_PROVIDERS = (
    "Plant photos, plant chat and care context go to Anthropic. City coordinates go to Open-Meteo. "
    "Scenery prompts go to Meta only while art is on. Photos go to Pl@ntNet only while that switch is on."
)
DATA_DELETION = (
    "A photo can be deleted by whoever sent it for 24 hours, or by the admin. The admin can archive "
    "or delete a plant for good. When a member is removed the admin can delete their chat history; "
    "their name stays on care history."
)
DATA_BACKUPS = (
    "Backups keep deleted data for up to 14 days. Anthropic's retention follows its own policy."
)
WEATHER_LABEL = "Weather history: "


class HelpTopic(StrEnum):
    tour = "tour"
    icons = "icons"
    soil = "soil"
    data = "data"


class HelpParams(ScreenParams):
    topic: HelpTopic = HelpTopic.tour
    page: int = 0  # the tour step


async def tour_view(
    deps: BotDeps, index: int, rows: tuple[tuple[Button, ...], ...], *, back: bool
) -> View:
    """One tour screen with its approved illustration when one exists; the caller supplies the buttons."""
    name, title, body = TOUR[index]
    text = f"👋 <b>{esc(title)}</b>\n{index + 1} of {TOUR_STEPS}\n{esc(body)}"
    return View(text=text, photo=await art_photo(deps, f"ui:tour.{name}"), rows=rows, back=back)


def icons_text() -> str:
    lines = ["🎨 <b>What the icons mean</b>", "", "<b>Health</b>"]
    lines += [f"{STATUS_MARK[s]} {STATUS_WORD[s]}" for s in STATUS_MARK]
    lines += ["", "<b>Light</b>"]
    lines += [f"{LIGHT_MARK[b]} {LIGHT_WORD[b]}" for b in LIGHT_MARK]
    lines.append(f"{SCORCH_MARK} scorch risk: strong sun could burn the leaves")
    lines += ["", "<b>Care</b>"]
    for kind in (
        TaskKind.water,
        TaskKind.check,
        TaskKind.feed,
        TaskKind.rotate,
        TaskKind.photo_request,
    ):
        lines.append(f"{TASK_MARK[kind]} {TASK_WORD[kind].lower()}")
    lines += [
        "",
        "<b>Other</b>",
        f"{NEW_MARK} a new plant, still settling in",
        f"{CALIBRATING_MARK} I am still learning this plant's rhythm",
        f"{SUGGESTION_MARK} a suggestion: a person decides",
        f"{ARCHIVED_MARK} archived",
        f"{LOCK_MARK} not available right now",
        "",
        "Every icon sits beside a word, and every button says what it does.",
    ]
    return "\n".join(lines)


async def soil_text(deps: BotDeps) -> str:
    lines = ["👆 <b>How to check soil</b>", "The check depends on what the plant grows in."]
    for medium, name in MEDIUM_NAME.items():
        wording = deps.care_advisor.check_wording_for(medium, None)
        if wording is None:
            continue
        lines += ["", f"<b>{esc(name)}</b>", esc(wording.method_hint)]
        lines.append(" · ".join(esc(a.label) for a in wording.answers))
    lines += ["", "<b>Water only</b>", "Nothing to check. Change or top up the water on schedule."]
    return "\n".join(lines)


async def data_text(deps: BotDeps) -> str:
    settings = await deps.household.settings()
    attribution = deps.weather.attributions()[1]
    state = (
        f"Right now art is {'on' if settings.art_on else 'off'} and Pl@ntNet is "
        f"{'on' if settings.plantnet_on else 'off'}."
    )
    return "\n".join(
        [
            "🔐 <b>Your data</b>",
            "",
            "<b>Where it goes</b>",
            esc(DATA_PROVIDERS),
            esc(state),
            "",
            "<b>Deleting</b>",
            esc(DATA_DELETION),
            "",
            "<b>Backups</b>",
            esc(DATA_BACKUPS),
            "",
            "<b>Weather</b>",
            esc(deps.weather.attributions()[0]),
            esc(WEATHER_LABEL + attribution) + ".",
        ]
    )


class HelpScreen(Screen[NoParams]):
    name = "help"
    code = "ih"
    params_model = NoParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        reg = registry_of(self._c)

        def topic(
            label: str, which: HelpTopic, intent: ButtonIntent = ButtonIntent.neutral
        ) -> Button:
            return screen_button(reg, label, "help_topic", HelpParams(topic=which), intent=intent)

        text = "❓ <b>Help</b>\nA short guide to PlantNurse. Pick a topic."
        buttons = [
            topic("🧭 Quick tour", HelpTopic.tour, ButtonIntent.main),
            topic("🎨 What the icons mean", HelpTopic.icons),
            topic("👆 How to check soil", HelpTopic.soil),
            topic("🔐 Your data", HelpTopic.data),
        ]
        return View(text=text, rows=grid(buttons, 1))


class HelpTopicScreen(Screen[HelpParams]):
    name = "help_topic"
    code = "it"
    params_model = HelpParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: HelpParams) -> View:
        reg = registry_of(self._c)
        deps = ctx.deps
        if params.topic is HelpTopic.tour:
            index = min(max(params.page, 0), TOUR_STEPS - 1)
            if index < TOUR_STEPS - 1:
                nxt = screen_button(
                    reg,
                    "Next →",
                    "help_topic",
                    HelpParams(topic=HelpTopic.tour, page=index + 1),
                    intent=ButtonIntent.main,
                )
            else:
                nxt = screen_button(reg, "✅ Done", "help", intent=ButtonIntent.main)
            return await tour_view(deps, index, ((nxt,),), back=True)
        if params.topic is HelpTopic.icons:
            return View(text=icons_text())
        if params.topic is HelpTopic.soil:
            return View(text=await soil_text(deps))
        return View(text=await data_text(deps))


def register(ext: BotExtensions) -> None:
    ext.screens.add(HelpScreen(ext.container))
    ext.screens.add(HelpTopicScreen(ext.container))
