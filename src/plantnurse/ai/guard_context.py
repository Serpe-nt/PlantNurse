"""The ports of the ai intelligence modules and G, the system message after the first user message.

G carries today's facts and the guarded advice (ai-routes.md 3.1): the household-local date and weekday,
the growth season, the heating season, the weather line, then `Engine.guarded_advice` with its evidence.
T31 and T36 reuse `build_guard`. Every engine-written text that may hold a member's name is fenced whole.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, cast
from zoneinfo import ZoneInfo

from plantnurse.ai.fence import fence
from plantnurse.ai.routes import FENCE_CAPS
from plantnurse.clock import Clock
from plantnurse.domain.ai import SpeciesKnowledge, SpeciesProfile
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine, GuardedAdvice
from plantnurse.domain.enums import CareOrigin, GrowthSeason, PotSize
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.services import (
    Care,
    CareEntry,
    Evidence,
    Health,
    Household,
    Inventory,
    Notes,
    Photos,
    Plant,
)

logger = logging.getLogger(__name__)


def care_flags(entry: CareEntry) -> str:
    """` (reported at intake, approximate)` for a care entry that is not a plain recorded fact, else ``.

    Intake and approximate care reach the model labelled as estimates (CLAUDE.md, care-rules 2)."""
    flags = [
        *(["reported at intake"] if entry.origin is CareOrigin.intake else []),
        *(["approximate"] if entry.approximate else []),
    ]
    return f" ({', '.join(flags)})" if flags else ""


WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


@dataclass(frozen=True)
class Ports:
    """The other packages' protocols, resolved when a call is made (they register after ai does)."""

    get: Callable[[type[Any]], Any]
    has: Callable[[type[object]], bool]

    @property
    def inventory(self) -> Inventory:
        return cast(Inventory, self.get(Inventory))

    @property
    def photos(self) -> Photos:
        return cast(Photos, self.get(Photos))

    @property
    def health(self) -> Health:
        return cast(Health, self.get(Health))

    @property
    def care(self) -> Care:
        return cast(Care, self.get(Care))

    @property
    def notes(self) -> Notes:
        return cast(Notes, self.get(Notes))

    @property
    def household(self) -> Household:
        return cast(Household, self.get(Household))

    @property
    def engine(self) -> Engine:
        return cast(Engine, self.get(Engine))

    @property
    def species(self) -> SpeciesKnowledge:
        return cast(SpeciesKnowledge, self.get(SpeciesKnowledge))

    @property
    def light(self) -> Light | None:
        return cast(Light, self.get(Light)) if self.has(Light) else None

    @property
    def weather(self) -> Weather | None:
        return cast(Weather, self.get(Weather)) if self.has(Weather) else None

    @property
    def advisor(self) -> CareAdvisor | None:
        return cast(CareAdvisor, self.get(CareAdvisor)) if self.has(CareAdvisor) else None


async def profile_of(ports: Ports, plant: Plant) -> SpeciesProfile:
    """The stored profile of the plant's species, else the built-in generic one. Never an API call."""
    if plant.species_key is not None:
        found = await ports.species.get(plant.species_key)
        if found is not None:
            return found
    return ports.species.generic_profile()


async def local_today(ports: Ports, clock: Clock) -> date:
    zone = await ports.household.time_zone()
    return clock.now().astimezone(ZoneInfo(zone)).date()


def _evidence(line: Evidence) -> str:
    kind = "estimate" if line.is_estimate else "fact"
    return f"- {kind}: {fence('evidence', 'user', line.summary, FENCE_CAPS['evidence'])}"


def pot_is_assumed(pot_size: PotSize, diameter_cm: float | None) -> bool:
    """True when the technique's amount range rests on the assumed pot (care-advisor.md section 3 rule 1).

    GuardedAdvice does not carry Technique.amount_is_estimate, so this reads the same plant facts the
    technique does: with neither a diameter nor a size preset it assumes a pot, and the range is an estimate."""
    return diameter_cm is None and pot_size is PotSize.unknown


def render_advice(advice: GuardedAdvice, *, range_is_estimate: bool = False) -> list[str]:
    lines = ["Guarded advice (authoritative, never contradict it):"]
    lines.append(f"Allowed action: {advice.action.value}")
    if advice.amount_ml is not None:
        lines.append(f"Amount: {advice.amount_ml} ml")
    if advice.amount_range_ml is not None:
        low, high = advice.amount_range_ml
        label = " (estimate: the pot size is not known)" if range_is_estimate else ""
        lines.append(f"Amount range for this pot: {low} to {high} ml{label}")
    if advice.technique:
        lines.append(f"Technique: {advice.technique}")
    if advice.check_kind is not None:
        lines.append(f"Check by: {advice.check_kind.value}")
    lines.append(f"Feeding: {advice.feed.value}")
    if advice.next_on is not None:
        lines.append(
            f"Next care day (estimate unless a task fixes it): {advice.next_on.isoformat()}"
        )
    for hold in advice.holds:
        lines.append(
            f"Hold on {hold.kind}: {fence('evidence', 'user', hold.reason, FENCE_CAPS['evidence'])}"
        )
        lines.extend(_evidence(e) for e in hold.evidence)
    lines.extend(_evidence(e) for e in advice.evidence)
    lines.extend(_evidence(e) for e in advice.estimates)
    for alert in advice.alerts:
        lines.append(
            f"Alert ({alert.kind}): {fence('evidence', 'user', alert.summary, FENCE_CAPS['evidence'])}"
        )
    return lines


@dataclass(frozen=True)
class GuardContext:
    text: str
    advice: GuardedAdvice | None  # None when the engine could not answer


async def build_guard(ports: Ports, clock: Clock, plant: Plant) -> GuardContext:
    """G for one plant. When the engine is not available G says so and forbids watering and feeding advice."""
    today = await local_today(ports, clock)
    profile = await profile_of(ports, plant)
    season = GrowthSeason.rest if today.month in profile.dormancy_months else GrowthSeason.growing
    lines = [
        f"Today: {today.isoformat()} ({WEEKDAYS[today.weekday()]})",
        f"Growth season for this plant: {season.value}",
    ]
    weather = ports.weather
    heating = "unknown"
    summary = None
    if weather is not None:
        with contextlib.suppress(NotAvailable):
            heating = "on" if (await weather.heating_season()).on else "off"
        with contextlib.suppress(NotAvailable):
            summary = await weather.summary(today)
    lines.append(f"Heating season: {heating}")
    if summary is not None:
        kind = "forecast" if summary.is_forecast else "measured weather"
        lines.append(
            f"Weather today ({kind}): {summary.condition.value}, "
            f"{summary.min_temperature_c:.0f} to {summary.max_temperature_c:.0f} C, "
            f"{summary.precipitation_mm:.1f} mm precipitation, "
            f"{summary.mean_daytime_cloud_cover:.0f} percent cloud"
        )
    advice: GuardedAdvice | None = None
    try:
        advice = await ports.engine.guarded_advice(plant.id)
        lines.extend(
            render_advice(
                advice,
                range_is_estimate=pot_is_assumed(plant.pot_size, plant.pot_diameter_cm),
            )
        )
    except NotAvailable:
        logger.warning("guarded advice not available", extra={"plant_id": int(plant.id)})
        lines.append(
            "Guarded advice: not available right now. Do not advise watering or feeding; "
            "advise checking the soil first."
        )
    return GuardContext("\n".join(lines), advice)
