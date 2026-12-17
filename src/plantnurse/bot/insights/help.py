"""Help: a guided tour, what the icons mean, how to check soil, and where your data goes."""

from __future__ import annotations

from enum import StrEnum

from plantnurse.bot.insights.constants import TOUR_STEPS
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.images import art_photo
from plantnurse.bot.registry import registry_of
from plantnurse.bot.screens import grid
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import light_word, on_off, status_word, task_in_sentence
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import (
    ARCHIVED_MARK,
    LIGHT_MARK,
    LOCK_MARK,
    NEW_MARK,
    SCORCH_MARK,
    STATUS_MARK,
    SUGGESTION_MARK,
    TASK_MARK,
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
from plantnurse.domain.enums import GrowingMedium, Language, TaskKind

# The three tour screens' art names; the art keys are ui:tour.<name> (art.md). Words: COPY tour.<name>.title/body.
TOUR_NAMES: tuple[str, ...] = ("about", "messages", "switches")
TOUR: tuple[tuple[str, str, str], ...] = tuple(  # English
    (n, COPY.t(Language.en, f"tour.{n}.title"), COPY.t(Language.en, f"tour.{n}.body"))
    for n in TOUR_NAMES
)
MEDIUM_NAME = {  # English
    m: COPY.t(Language.en, f"medium.{m.value}")
    for m in (
        GrowingMedium.soil,
        GrowingMedium.bark,
        GrowingMedium.clay_pebbles_reservoir,
        GrowingMedium.water_culture,
    )
}
DATA_PROVIDERS = COPY.t(Language.en, "help.providers")
DATA_DELETION = COPY.t(Language.en, "help.deletion")
DATA_BACKUPS = COPY.t(Language.en, "help.backups")
WEATHER_LABEL = COPY.t(Language.en, "help.weather_label")


class HelpTopic(StrEnum):
    tour = "tour"
    icons = "icons"
    soil = "soil"
    data = "data"


class HelpParams(ScreenParams):
    topic: HelpTopic = HelpTopic.tour
    page: int = 0  # the tour step


async def tour_view(
    deps: BotDeps,
    index: int,
    rows: tuple[tuple[Button, ...], ...],
    *,
    back: bool,
    lang: Language = Language.en,
) -> View:
    """One tour screen with its approved illustration when one exists; the caller supplies the buttons."""
    name = TOUR_NAMES[index]
    text = COPY.t(
        lang,
        "tour.view",
        title=esc(COPY.t(lang, f"tour.{name}.title")),
        n=index + 1,
        total=TOUR_STEPS,
        body=esc(COPY.t(lang, f"tour.{name}.body")),
    )
    return View(text=text, photo=await art_photo(deps, f"ui:tour.{name}"), rows=rows, back=back)


def icons_text(lang: Language = Language.en) -> str:
    lines = [COPY.t(lang, "help.icons.title"), "", COPY.t(lang, "help.icons.health")]
    lines += [f"{STATUS_MARK[s]} {status_word(lang, s)}" for s in STATUS_MARK]
    lines += ["", COPY.t(lang, "help.icons.light")]
    lines += [f"{LIGHT_MARK[b]} {light_word(lang, b)}" for b in LIGHT_MARK]
    lines.append(COPY.t(lang, "help.icons.scorch", mark=SCORCH_MARK))
    lines += ["", COPY.t(lang, "help.icons.care")]
    for kind in (
        TaskKind.water,
        TaskKind.check,
        TaskKind.feed,
        TaskKind.rotate,
        TaskKind.photo_request,
    ):
        lines.append(f"{TASK_MARK[kind]} {task_in_sentence(lang, kind)}")
    lines += [
        "",
        COPY.t(lang, "help.icons.other"),
        COPY.t(lang, "help.icons.new", mark=NEW_MARK),
        COPY.t(lang, "help.icons.suggestion", mark=SUGGESTION_MARK),
        COPY.t(lang, "help.icons.archived", mark=ARCHIVED_MARK),
        COPY.t(lang, "help.icons.lock", mark=LOCK_MARK),
        "",
        COPY.t(lang, "help.icons.foot"),
    ]
    return "\n".join(lines)


async def soil_text(deps: BotDeps, lang: Language = Language.en) -> str:
    lines = [COPY.t(lang, "help.soil.title")]
    for medium in MEDIUM_NAME:
        wording = deps.care_advisor.check_wording_for(medium, None, lang=lang)
        if wording is None:
            continue
        lines += [
            "",
            f"<b>{esc(COPY.t(lang, f'medium.{medium.value}'))}</b>",
            esc(wording.method_hint),
        ]
        lines.append(" · ".join(esc(a.label) for a in wording.answers))
    lines += ["", COPY.t(lang, "help.soil.water_only"), COPY.t(lang, "help.soil.water_only_body")]
    return "\n".join(lines)


async def data_text(deps: BotDeps, lang: Language = Language.en) -> str:
    settings = await deps.household.settings()
    attribution = deps.weather.attributions()[1]
    state = COPY.t(
        lang,
        "help.data.state",
        art=on_off(lang, settings.art_on),
        plantnet=on_off(lang, settings.plantnet_on),
    )
    return "\n".join(
        [
            COPY.t(lang, "help.data.title"),
            "",
            COPY.t(lang, "help.data.where"),
            esc(COPY.t(lang, "help.providers")),
            esc(await deps.art.disclosure(lang=lang) or COPY.t(lang, "help.meta")),
            esc(state),
            "",
            COPY.t(lang, "help.data.deleting"),
            esc(COPY.t(lang, "help.deletion")),
            "",
            COPY.t(lang, "help.data.backups"),
            esc(COPY.t(lang, "help.backups")),
            "",
            COPY.t(lang, "help.data.weather"),
            esc(deps.weather.attributions()[0]),
            esc(COPY.t(lang, "help.weather_label") + attribution) + ".",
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

        lang = ctx.lang
        text = COPY.t(lang, "help.title")
        buttons = [
            topic(COPY.t(lang, "help.t.tour"), HelpTopic.tour, ButtonIntent.main),
            topic(COPY.t(lang, "help.t.icons"), HelpTopic.icons),
            topic(COPY.t(lang, "help.t.soil"), HelpTopic.soil),
            topic(COPY.t(lang, "help.t.data"), HelpTopic.data),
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
                    UI.t(ctx.lang, "nav.next"),
                    "help_topic",
                    HelpParams(topic=HelpTopic.tour, page=index + 1),
                    intent=ButtonIntent.main,
                )
            else:
                nxt = screen_button(
                    reg, UI.t(ctx.lang, "nav.done"), "help", intent=ButtonIntent.main
                )
            return await tour_view(deps, index, ((nxt,),), back=True, lang=ctx.lang)
        if params.topic is HelpTopic.icons:
            return View(text=icons_text(ctx.lang))
        if params.topic is HelpTopic.soil:
            return View(text=await soil_text(deps, ctx.lang))
        return View(text=await data_text(deps, ctx.lang))


def register(ext: BotExtensions) -> None:
    ext.screens.add(HelpScreen(ext.container))
    ext.screens.add(HelpTopicScreen(ext.container))
