"""Light advice: the best spot in words, stepped moves, the seasonal look-ahead (care-advisor.md section 5)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from plantnurse.care import constants as k
from plantnurse.care.copy import CARE
from plantnurse.care.deps import Deps
from plantnurse.care.store import Store
from plantnurse.care.wording import EN, month_of
from plantnurse.domain.care_advisor import BestSpotAdvice, SpotOption, SpotPlace, SteppedMove
from plantnurse.domain.enums import (
    BestSpotOutcome,
    HeatmapSpotKind,
    IssueKey,
    Language,
    LightBand,
    ProtocolKind,
    TaskKind,
    TaskOrigin,
    UnavailableReason,
    Wall,
)
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import (
    RatedSpot,
    RoomFrame,
    WindowFrame,
    compass8,
    right_when_facing,
    wall_azimuth,
    window_span,
)
from plantnurse.domain.services import Plant, Room, Window
from plantnurse.i18n import fmt_number

LOW = (LightBand.too_dark, LightBand.low)


def _half(value: float) -> float:
    # half up: round() ties go to even (0.25 -> 0, 1.25 -> 1)
    return math.floor(value * 2 + 0.5) / 2


def _frame(room: Room) -> RoomFrame:
    return RoomFrame(
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
    )


def _wframe(w: Window) -> WindowFrame:
    return WindowFrame(
        wall=w.wall, offset_m=w.offset_m, width_m=w.width_m, height_m=w.height_m,
        sill_m=w.sill_m, reveal_depth_m=w.reveal_depth_m,
    )  # fmt: skip


def _wall_distance(room: Room, wall: Wall, x: float, y: float) -> float:
    return {Wall.A: room.depth_m - y, Wall.B: room.width_m - x, Wall.C: y, Wall.D: x}[wall]


def _lateral(room: Room, w: Window, x: float, y: float) -> float:
    """Distance of the point from the window's centre along the wall, positive to the right facing it."""
    span = window_span(_frame(room), _wframe(w))
    cx, cy = (span.start[0] + span.end[0]) / 2, (span.start[1] + span.end[1]) / 2
    rx, ry = right_when_facing(w.wall)
    return (x - cx) * rx + (y - cy) * ry


@dataclass(frozen=True)
class Where:
    """What the words of a spot say, as codes: two spots with an equal Where read the same."""

    room_id: int
    position: str  # from_wall, sill, right_by, metre_back or metres_back
    metres: float  # half-metre distance of from_wall and metres_back, else 0
    wall: str | None = None  # the nearest wall of a room without windows
    facing: str | None = None  # compass8 of the window the words refer to
    number: int | None = None  # its number among windows of that direction, when several
    side: str | None = None  # right or left of the window
    height: str | None = None  # a key of constants.HEIGHT_WORDS


def where_of(room: Room, spot: RatedSpot) -> Where:
    """Where a spot lies relative to the nearest window of the room (care-advisor.md 5 rule 7)."""
    x, y = spot.spot.x_m, spot.spot.y_m
    if not room.windows:
        walls = {w: _wall_distance(room, w, x, y) for w in Wall}
        wall = min(walls, key=lambda w: (walls[w], w.value))
        return Where(room.id, "from_wall", _half(walls[wall]), wall=wall.value)
    win = next((w for w in room.windows if w.id == spot.spot.window_id), None)
    if win is None:
        win = min(
            room.windows,
            key=lambda w: (
                abs(_wall_distance(room, w.wall, x, y)) + abs(_lateral(room, w, x, y)),
                w.id,
            ),
        )
    facing = compass8(wall_azimuth(room.rotation_deg, win.wall)).value
    same = [
        w for w in room.windows if compass8(wall_azimuth(room.rotation_deg, w.wall)).value == facing
    ]
    # one fixed reference window, so the order is the position along the wall, left to right
    ref = same[0]
    same.sort(key=lambda w: (_lateral(room, ref, *_centre(room, w)), w.id))
    number = same.index(win) + 1 if len(same) > 1 else None
    metres = 0.0
    if spot.spot.kind is HeatmapSpotKind.sill:
        position = "sill"
    else:
        d = _wall_distance(room, win.wall, x, y)
        if d < k.SPOT_BANDS_M[0]:
            position = "right_by"
        elif d < k.SPOT_BANDS_M[1]:
            position = "metre_back"
        else:
            position, metres = "metres_back", _half(d)
    side_of = _lateral(room, win, x, y)
    side = None
    if side_of > win.width_m / 2 + k.SPOT_SIDE_M:
        side = "right"
    elif side_of < -(win.width_m / 2 + k.SPOT_SIDE_M):
        side = "left"
    height = None
    if spot.spot.kind is not HeatmapSpotKind.sill:
        height = min(k.HEIGHT_WORDS, key=lambda hw: abs(hw[0] - spot.spot.height_m))[1]
    return Where(room.id, position, metres, None, facing, number, side, height)


def spot_words(room: Room, spot: RatedSpot, lang: Language = EN) -> str:
    """ "{Room}: {position}" in the reader's language."""
    return words_of(room, where_of(room, spot), lang)


def words_of(room: Room, where: Where, lang: Language = EN) -> str:
    t = CARE.t
    metres = fmt_number(lang, where.metres, None)
    if where.wall is not None:
        key = "spot.from_wall_one" if where.metres == 1.0 else "spot.from_wall"
        text = t(lang, key, metres=metres, wall=where.wall)
        return t(lang, "spot.words", room=room.name, text=text)
    assert where.facing is not None
    direction = t(lang, f"dir.{where.facing}")
    label = (
        t(lang, "window.label", direction=direction)
        if where.number is None
        else t(lang, "window.numbered", direction=direction, n=where.number)
    )
    text = t(lang, f"spot.{where.position}", metres=metres, window=label)
    if where.side is not None:
        text += t(lang, f"spot.side_{where.side}")
    if where.height is not None:
        text += t(lang, f"spot.height_{where.height}")
    return t(lang, "spot.words", room=room.name, text=text)


def _centre(room: Room, w: Window) -> tuple[float, float]:
    span = window_span(_frame(room), _wframe(w))
    return (span.start[0] + span.end[0]) / 2, (span.start[1] + span.end[1]) / 2


class Spots:
    def __init__(self, deps: Deps, store: Store) -> None:
        self.d = deps
        self.s = store

    def _not_available(
        self, plant_id: PlantId, reason: UnavailableReason, lang: Language
    ) -> BestSpotAdvice:
        outdoor = reason is UnavailableReason.outdoor
        return BestSpotAdvice(
            plant_id=plant_id,
            outcome=BestSpotOutcome.not_available,
            key="spot.not_available",
            text=CARE.t(lang, "spot.outdoor" if outdoor else "spot.unavailable"),
            current_band=None,
            current_dli=None,
            spots=(),
            scorch_warning=None,
            unavailable_reason=reason,
        )

    async def _hold(self, plant_id: PlantId) -> bool:
        """The first two weeks of an episode, unless the open diagnosis names light."""
        episode = await self.s.active(plant_id, ProtocolKind.recovery)
        if episode is None:
            return False
        started = await self.d.local(episode.started_at)
        if await self.d.today() >= started + timedelta(days=k.HOLD_IN_PLACE_DAYS):
            return False
        diagnosis = await self.d.health.open_diagnosis(plant_id)
        return diagnosis is None or diagnosis.content.issue_key not in (
            IssueKey.low_light,
            IssueKey.scorch,
        )

    async def best_spot(self, plant_id: PlantId, lang: Language = EN) -> BestSpotAdvice:
        plant = await self.d.inventory.plant(plant_id)
        if plant.outdoor:
            return self._not_available(plant_id, UnavailableReason.outdoor, lang)
        light = self.d.light
        if light is None:
            return self._not_available(plant_id, UnavailableReason.service_unavailable, lang)
        profile = await self.d.profile(plant)
        try:
            verdict = await light.light_verdict(
                plant_id, profile.light_class, profile.sun_tolerance
            )
            cmp = await light.compare_spots(
                plant_id, profile.light_class, sun_tolerance=profile.sun_tolerance
            )
            outlook = await light.outlook(plant_id, profile.light_class, profile.sun_tolerance)
        except NotAvailable as err:
            return self._not_available(plant_id, err.reason, lang)
        warning = next(
            (
                CARE.t(lang, "spot.scorch_warning", month=month_of(lang, m.month))
                for m in outlook.months[1 : 1 + k.SCORCH_LOOKAHEAD_MONTHS]
                if m.spring_rise_scorch
            ),
            None,
        )
        band, dli, scorch = verdict.band, verdict.growing_season_dli, verdict.scorch_risk

        def done(
            outcome: BestSpotOutcome, text: str, spots: tuple[SpotOption, ...] = ()
        ) -> BestSpotAdvice:
            return BestSpotAdvice(
                plant_id=plant_id, outcome=outcome, key=f"spot.{outcome.value}", text=text,
                current_band=band, current_dli=dli, spots=spots, scorch_warning=warning,
            )  # fmt: skip

        if not scorch and band not in LOW:
            return done(BestSpotOutcome.fine, CARE.t(lang, "spot.fine"))
        if await self._hold(plant_id):
            return done(BestSpotOutcome.hold_in_place, CARE.t(lang, "spot.hold_in_place"))
        if not cmp.ranked and cmp.rooms_without_heatmap:
            return self._not_available(plant_id, UnavailableReason.computing, lang)
        pool = [c for c in cmp.ranked if not self._is_current(plant, c)]
        if scorch:
            pool = [c for c in pool if not c.scorch_risk]
        dark = date_in(await self.d.today(), await self.d.dark_months())
        compare_only = dark and not scorch and band in LOW
        th = cmp.thresholds
        if compare_only:
            chosen = [c for c in pool if c.growing_season_dli > dli]
            if not chosen:
                return done(
                    BestSpotOutcome.brightest_already, CARE.t(lang, "spot.brightest_already")
                )
        else:
            chosen = [c for c in pool if c.growing_season_dli >= th.good_growth_min]
            if not chosen:
                chosen = [
                    c
                    for c in pool
                    if c.growing_season_dli >= th.survival_min and c.growing_season_dli > dli
                ]
            if not chosen:
                # too much sun, not too little: "no adequate spot" would say the opposite
                if scorch:
                    return done(BestSpotOutcome.fine, CARE.t(lang, "spot.no_shadier_spot"))
                return done(BestSpotOutcome.no_adequate_spot, CARE.t(lang, "spot.no_adequate_spot"))
        order = {LightBand.good: 0, LightBand.very_bright: 1}
        chosen.sort(
            key=lambda c: (
                0 if compare_only else order.get(c.band, 2),
                -c.growing_season_dli, c.room_id, c.spot.x_m, c.spot.y_m,
            )
        )  # fmt: skip
        rooms: dict[int, Room] = {}
        options: list[SpotOption] = []
        seen: set[Where] = set()
        for cand in chosen:
            room = rooms.get(cand.room_id) or await self.d.inventory.room(cand.room_id)
            rooms[cand.room_id] = room
            where = where_of(room, cand)
            if where in seen:  # the same spot in words: keep the best one
                continue
            seen.add(where)
            place = self._place(cand, words_of(room, where, lang), compare_only)
            step = None
            if cand.growing_season_dli > k.STEP_RATIO * dli:
                step = await self._step(pool, cand, dli, rooms, compare_only, lang)
            options.append(SpotOption(place=place, step=step))
            if len(options) == k.MAX_SPOTS:
                break
        head = CARE.t(lang, "spot.head_compare" if compare_only else "spot.head_move")
        outcome = BestSpotOutcome.compare_only if compare_only else BestSpotOutcome.move
        return done(outcome, head, tuple(options))

    @staticmethod
    def _place(c: RatedSpot, words: str, compare_only: bool) -> SpotPlace:
        return SpotPlace(
            room_id=c.room_id, x_m=c.spot.x_m, y_m=c.spot.y_m, height_m=c.spot.height_m,
            window_id=c.spot.window_id, words=words, band=None if compare_only else c.band,
            growing_season_dli=c.growing_season_dli, scorch=bool(c.scorch_risk),
        )  # fmt: skip

    async def _step(
        self,
        pool: list[RatedSpot],
        final: RatedSpot,
        current: float,
        rooms: dict[int, Room],
        compare_only: bool,
        lang: Language,
    ) -> SteppedMove | None:
        between = [c for c in pool if current < c.growing_season_dli < final.growing_season_dli]
        if not between:
            return None
        mid = (current + final.growing_season_dli) / 2
        first = min(
            between,
            key=lambda c: (abs(c.growing_season_dli - mid), c.room_id, c.spot.x_m, c.spot.y_m),
        )
        room = rooms.get(first.room_id) or await self.d.inventory.room(first.room_id)
        rooms[first.room_id] = room
        return SteppedMove(
            first=self._place(first, spot_words(room, first, lang), compare_only),
            days=k.STEP_DAYS,
            text=CARE.n(lang, "spot.step", k.STEP_DAYS),
        )

    @staticmethod
    def _is_current(plant: Plant, c: RatedSpot) -> bool:
        p = plant.placement
        if p is None or p.room_id != c.room_id or p.x_m is None or p.y_m is None:
            return False
        return math.hypot(c.spot.x_m - p.x_m, c.spot.y_m - p.y_m) <= k.CURRENT_SPOT_RADIUS_M

    # -- the seasonal look-ahead (the daily job) -----------------------------------------------
    async def look_ahead(self, plant: Plant) -> None:
        light = self.d.light
        if (
            light is None
            or plant.outdoor
            or plant.archived_at is not None
            or plant.placement is None
        ):
            return
        profile = await self.d.profile(plant)
        try:
            outlook = await light.outlook(plant.id, profile.light_class, profile.sun_tolerance)
        except NotAvailable:
            return
        today = await self.d.today()
        for i, m in enumerate(outlook.months):
            changed = m.spring_rise_scorch or (
                i > 0 and m.month_band is not outlook.months[i - 1].month_band
            )
            first = date(m.year, m.month, 1)
            due = first - timedelta(days=k.SEASONAL_LEAD_DAYS)
            if not changed or today < due or today >= first:
                continue
            season = _season(m.year, m.month)
            month = month_of(EN, m.month)  # a stored payload text: English
            if m.spring_rise_scorch:
                text = CARE.t(EN, "seasonal.scorch", month=month)
            else:
                brighter = _rank(m.month_band) > _rank(outlook.months[i - 1].month_band)
                text = CARE.t(
                    EN, "seasonal.brighter" if brighter else "seasonal.dimmer", month=month
                )
            await self.d.occurrence(
                plant.id,
                TaskKind.seasonal_advice,
                TaskOrigin.seasonal_advice,
                max(due, today),
                f"care:seasonal:{plant.id}:{season}",
                payload={
                    "month": f"{m.year}-{m.month:02d}",
                    "band": m.month_band.value,
                    "spring_scorch": m.spring_rise_scorch,
                    "text": text,
                },
            )


def date_in(day: date, months: tuple[int, ...]) -> bool:
    return day.month in months


def _rank(band: LightBand) -> int:
    return list(LightBand).index(band)


def _season(year: int, month: int) -> str:
    """Meteorological season key; DJF counts to the year of its January."""
    if month in (3, 4, 5):
        return f"{year}:MAM"
    if month in (6, 7, 8):
        return f"{year}:JJA"
    if month in (9, 10, 11):
        return f"{year}:SON"
    return f"{year + (month == 12)}:DJF"
