"""Light (card action): the sun chart, the verdict in words, and where else the plant could stand."""

from __future__ import annotations

from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.images import render_photo
from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.copy import estimate_word, light_word
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import LIGHT_MARK, SCORCH_MARK
from plantnurse.container import Container
from plantnurse.domain.bot_framework import (
    BotExtensions,
    PhotoRef,
    PlantParams,
    RoomAction,
    RoomParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.care_advisor import BestSpotAdvice, SpotOption
from plantnurse.domain.enums import HeightSource, Language, UnavailableReason
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import RoomId
from plantnurse.domain.services import Plant
from plantnurse.i18n import fmt_number

NOT_AVAILABLE = {  # English; screens word them per reader
    r: COPY.t(Language.en, f"light.na.{r.value}")
    for r in (
        UnavailableReason.no_location,
        UnavailableReason.no_placement,
        UnavailableReason.not_computed,
        UnavailableReason.computing,
        UnavailableReason.service_unavailable,
        UnavailableReason.outdoor,
    )
}
MAP_LEGEND = COPY.t(Language.en, "light.legend")
_NA_KEYS = frozenset(f"light.na.{r.value}" for r in NOT_AVAILABLE)


def spot_line(option: SpotOption, lang: Language = Language.en) -> list[str]:
    place = option.place
    band = (
        COPY.t(lang, "light.band", mark=LIGHT_MARK[place.band], word=light_word(lang, place.band))
        if place.band is not None
        else ""
    )
    flag = " " + COPY.t(lang, "light.flag", mark=SCORCH_MARK) if place.scorch else ""
    lines = [
        COPY.t(
            lang,
            "light.spot",
            words=esc(place.words),
            band=band,
            dli=fmt_number(lang, place.growing_season_dli, 1),
            estimate=estimate_word(lang),
            flag=flag,
        )
    ]
    if option.step is not None:
        lines.append(COPY.t(lang, "light.step", text=esc(option.step.text)))
    return lines


def advice_lines(advice: BestSpotAdvice, lang: Language = Language.en) -> list[str]:
    lines = [esc(advice.text)]
    for option in advice.spots:
        lines += spot_line(option, lang)
    if advice.scorch_warning:
        lines.append(f"{SCORCH_MARK} {esc(advice.scorch_warning)}")
    return lines


class LightScreen(Screen[PlantParams]):
    name = "light"
    code = "il"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        deps = ctx.deps
        plant = await deps.inventory.plant(params.plant_id)
        lang = ctx.lang
        lines = [COPY.t(lang, "light.title", name=esc(plant.nickname))]
        lines += await self._verdict(ctx, plant)
        advice = await soft_call(
            "light", "best_spot", lambda: deps.care_advisor.best_spot(plant.id, lang=lang), None
        )
        if advice is not None:
            if advice.unavailable_reason is not None and not advice.spots:
                reason = advice.unavailable_reason
                known = f"light.na.{reason.value}" in _NA_KEYS
                line = esc(COPY.t(lang, f"light.na.{reason.value}") if known else advice.text)
                if line not in lines:  # the verdict may have said the same already
                    lines.append(line)
            else:
                lines += ["", *advice_lines(advice, lang)]
        photo = await soft_call("light", "chart", lambda: self._chart(ctx, plant), None)
        return View(text="\n".join(lines), photo=photo)

    @staticmethod
    async def _chart(ctx: ScreenContext, plant: Plant) -> PhotoRef:
        return render_photo(ctx.deps, await ctx.deps.render.sun_chart(plant.id, lang=ctx.lang))

    @staticmethod
    async def _verdict(ctx: ScreenContext, plant: Plant) -> list[str]:
        deps = ctx.deps
        lang = ctx.lang
        if plant.species_key is None:
            return [COPY.t(lang, "light.needs_species")]
        key = plant.species_key
        profile = await soft_call("light", "species", lambda: deps.species.get(key), None)
        if profile is None:
            return [COPY.t(lang, "light.needs_species")]
        try:
            verdict = await deps.light.light_verdict(
                plant.id, profile.light_class, profile.sun_tolerance
            )
        except NotAvailable as exc:
            return [COPY.t(lang, f"light.na.{exc.reason.value}")]
        except NotFound:
            return [COPY.t(lang, "light.na.no_placement")]
        estimate = estimate_word(lang)
        lines = [
            COPY.t(
                lang,
                "light.verdict",
                mark=LIGHT_MARK[verdict.band],
                word=light_word(lang, verdict.band),
                estimate=estimate,
            ),
            COPY.t(
                lang,
                "light.dli",
                dli=fmt_number(lang, verdict.growing_season_dli, 1),
                estimate=estimate,
            ),
        ]
        if verdict.scorch_risk:
            lines.append(COPY.t(lang, "light.scorch", mark=SCORCH_MARK))
        if not profile.reviewed:
            lines.append(COPY.t(lang, "light.unreviewed", estimate=estimate))
        placement = plant.placement
        if placement is not None:
            meters = COPY.t(lang, "light.meters", m=fmt_number(lang, placement.canopy_height_m, 1))
            if verdict.height_source is HeightSource.default:
                meters += COPY.t(lang, "light.height_est", estimate=estimate)
            lines.append(COPY.t(lang, "light.height", height=meters))
        return lines


class RoomMapScreen(Screen[RoomParams]):
    name = "room_map"
    code = "im"
    params_model = RoomParams

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: RoomParams) -> View:
        deps = ctx.deps
        room = await deps.inventory.room(params.room_id)
        text = COPY.t(
            ctx.lang,
            "light.map_title",
            name=esc(room.name),
            legend=COPY.t(ctx.lang, "light.legend"),
        )
        photo = await soft_call(
            "room_map",
            "image",
            lambda: self._map(ctx, room.id),
            None,
        )
        return View(text=text, photo=photo)

    @staticmethod
    async def _map(ctx: ScreenContext, room_id: RoomId) -> PhotoRef:
        return render_photo(ctx.deps, await ctx.deps.render.room_map(room_id, lang=ctx.lang))


def register(ext: BotExtensions) -> None:
    ext.screens.add(LightScreen(ext.container))
    ext.screens.add(RoomMapScreen(ext.container))
    ext.room_actions.add(RoomAction(key="room_map", label="🗺 Map", order=20, screen="room_map"))
