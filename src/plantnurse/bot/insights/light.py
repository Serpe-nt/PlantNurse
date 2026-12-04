"""Light (card action): the sun chart, the verdict in words, and where else the plant could stand."""

from __future__ import annotations

from plantnurse.bot.insights.images import render_photo
from plantnurse.bot.screens import soft_call
from plantnurse.bot.ui.text import esc
from plantnurse.bot.ui.theme import ESTIMATE_WORD, LIGHT_MARK, LIGHT_WORD, SCORCH_MARK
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
from plantnurse.domain.enums import HeightSource, UnavailableReason
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import RoomId
from plantnurse.domain.services import Plant

NOT_AVAILABLE = {
    UnavailableReason.no_location: "Light needs your city. The admin can set it in Settings.",
    UnavailableReason.no_placement: "Light needs a room for this plant. Move it into a room first.",
    UnavailableReason.not_computed: "Light is still being worked out. Try again later.",
    UnavailableReason.computing: "Light is being worked out right now. Try again in a few minutes.",
    UnavailableReason.service_unavailable: "Light is not available right now. Try again later.",
    UnavailableReason.outdoor: "Light comparison is for indoor plants.",
}
MAP_LEGEND = "Marks show where plants stand and how much light each one gets."


def spot_line(option: SpotOption) -> list[str]:
    place = option.place
    band = f"{LIGHT_MARK[place.band]} {LIGHT_WORD[place.band]}, " if place.band is not None else ""
    flag = f" {SCORCH_MARK} scorch risk" if place.scorch else ""
    lines = [
        f"• {esc(place.words)}: {band}daily light about {place.growing_season_dli:.1f} "
        f"mol/m² ({ESTIMATE_WORD}){flag}"
    ]
    if option.step is not None:
        lines.append(f"    Step: {esc(option.step.text)}")
    return lines


def advice_lines(advice: BestSpotAdvice) -> list[str]:
    lines = [esc(advice.text)]
    for option in advice.spots:
        lines += spot_line(option)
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
        lines = [f"☀️ <b>Light · {esc(plant.nickname)}</b>"]
        lines += await self._verdict(ctx, plant)
        advice = await soft_call(
            "light", "best_spot", lambda: deps.care_advisor.best_spot(plant.id), None
        )
        if advice is not None:
            if advice.unavailable_reason is not None and not advice.spots:
                lines.append(esc(NOT_AVAILABLE.get(advice.unavailable_reason, advice.text)))
            else:
                lines += ["", *advice_lines(advice)]
        photo = await soft_call("light", "chart", lambda: self._chart(ctx, plant), None)
        return View(text="\n".join(lines), photo=photo)

    @staticmethod
    async def _chart(ctx: ScreenContext, plant: Plant) -> PhotoRef:
        return render_photo(ctx.deps, await ctx.deps.render.sun_chart(plant.id))

    @staticmethod
    async def _verdict(ctx: ScreenContext, plant: Plant) -> list[str]:
        deps = ctx.deps
        if plant.species_key is None:
            return ["Light: needs the species first. Name it from the plant card."]
        key = plant.species_key
        profile = await soft_call("light", "species", lambda: deps.species.get(key), None)
        if profile is None:
            return ["Light: needs the species first. Name it from the plant card."]
        try:
            verdict = await deps.light.light_verdict(
                plant.id, profile.light_class, profile.sun_tolerance
            )
        except NotAvailable as exc:
            return [NOT_AVAILABLE[exc.reason]]
        except NotFound:
            return [NOT_AVAILABLE[UnavailableReason.no_placement]]
        lines = [
            f"{LIGHT_MARK[verdict.band]} <b>{LIGHT_WORD[verdict.band]}</b> for this plant "
            f"({ESTIMATE_WORD})",
            f"Daily light in the growing season: about {verdict.growing_season_dli:.1f} mol/m² a day "
            f"({ESTIMATE_WORD}).",
        ]
        if verdict.scorch_risk:
            lines.append(f"{SCORCH_MARK} Scorch risk: strong sun could burn the leaves.")
        if not profile.reviewed:
            lines.append(
                f"The care figures for this species are an {ESTIMATE_WORD}: not reviewed yet."
            )
        placement = plant.placement
        if placement is not None:
            height = f"{placement.canopy_height_m:.1f} m"
            if verdict.height_source is not HeightSource.entered:
                height += f" ({ESTIMATE_WORD}: nobody entered it)"
            lines.append(f"Plant height used: {height}")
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
        text = f"🗺 <b>{esc(room.name)}</b>\n{MAP_LEGEND}"
        photo = await soft_call(
            "room_map",
            "image",
            lambda: self._map(ctx, room.id),
            None,
        )
        return View(text=text, photo=photo)

    @staticmethod
    async def _map(ctx: ScreenContext, room_id: RoomId) -> PhotoRef:
        return render_photo(ctx.deps, await ctx.deps.render.room_map(room_id))


def register(ext: BotExtensions) -> None:
    ext.screens.add(LightScreen(ext.container))
    ext.screens.add(RoomMapScreen(ext.container))
    ext.room_actions.add(RoomAction(key="room_map", label="🗺 Map", order=20, screen="room_map"))
