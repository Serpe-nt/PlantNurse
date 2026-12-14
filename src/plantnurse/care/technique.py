# ruff: noqa: RUF001  (the normative strings of care-advisor.md use en dashes)
"""How to water: amounts, method and notes (care-advisor.md section 3)."""

from __future__ import annotations

import math

from plantnurse.care import constants as k
from plantnurse.care.deps import Deps
from plantnurse.care.pests import Pests
from plantnurse.care.risks import pot_diameter
from plantnurse.care.store import Store
from plantnurse.care.wording import AMOUNT_DOWN, AMOUNT_UP, GNAT_NOTE
from plantnurse.domain.care_advisor import Technique, TechniqueNote
from plantnurse.domain.enums import (
    CareKind,
    Drainage,
    GrowingMedium,
    RiskCloseReason,
    StandingRiskKind,
    WateringMethod,
)
from plantnurse.domain.ids import PlantId

LEARNED_KINDS = (StandingRiskKind.dries_too_fast, StandingRiskKind.chronically_wet)


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def amount_ml(volume: float, fraction: float, factor: float = 1.0) -> int:
    step = k.AMOUNT_STEP_ML
    return max(step, round_half_up(volume * fraction * factor / step) * step)


def _note(name: str, text: str) -> TechniqueNote:
    return TechniqueNote(key=f"technique.note.{name}", text=text)


def _amount_note(learned: float) -> str | None:
    p = round_half_up(abs(learned - 1) * 100)
    if p < 1:
        return None
    return (AMOUNT_UP if learned > 1 else AMOUNT_DOWN).format(p=p)


class Techniques:
    def __init__(self, deps: Deps, pests: Pests, store: Store) -> None:
        self.d = deps
        self.pests = pests
        self.s = store

    async def learned_factor(self, plant_id: PlantId, *, capped: bool) -> float:
        """The learned amount factor a (rule 2b), from risks opened after the latest non-voided repot."""
        risks = await self.s.risks_of(plant_id, open_only=False)
        learning = [
            r
            for r in risks
            if r.close_reason is not RiskCloseReason.dismissed and r.kind in LEARNED_KINDS
        ]
        # a repot older than every candidate risk changes nothing, so read only the newer entries
        repots = (
            [
                e.happened_at
                for e in await self.d.care.entries(
                    plant_id, since=min(r.opened_at for r in learning)
                )
                if e.kind is CareKind.repot
            ]
            if learning
            else []
        )
        since = max(repots, default=None)
        counted = [r for r in learning if since is None or r.opened_at > since]
        fast = sum(r.kind is StandingRiskKind.dries_too_fast for r in counted)
        wet = sum(r.kind is StandingRiskKind.chronically_wet for r in counted)
        low, high = k.LEARNED_RANGE
        a = min(max(k.LEARNED_FASTER**fast * k.LEARNED_WETTER**wet, low), high)
        outgrown = any(
            r.kind is StandingRiskKind.outgrown_pot and r.closed_at is None for r in risks
        )
        return min(a, 1.0) if capped or outgrown else a

    async def technique_for(self, plant_id: PlantId) -> Technique:
        plant = await self.d.inventory.plant(plant_id)
        profile = await self.d.profile(plant)
        diameter = pot_diameter(plant)
        estimate = diameter is None
        width = k.UNKNOWN_POT_CM if diameter is None else diameter
        height = plant.pot_height_cm or width  # null: as deep as it is wide
        volume = math.pi * width**2 * height / 4
        sensitivity = k.WATERING_FACTOR.get(await self.d.sensitivity(plant), 1.0)  # no profile: 1.0
        has_amount = plant.medium not in (
            GrowingMedium.bark,
            GrowingMedium.clay_pebbles_reservoir,
            GrowingMedium.water_culture,
        )
        learned = (
            await self.learned_factor(plant_id, capped=plant.drainage is Drainage.no)
            if has_amount
            else 1.0
        )
        factor = sensitivity * learned
        suffix = " (estimate)" if estimate else ""
        notes: list[TechniqueNote] = []
        lo: int | None = None
        hi: int | None = None
        if plant.medium is GrowingMedium.bark:
            method = WateringMethod.bark_soak
            text = "Soak for 10–15 minutes, then drain, when the roots look light and silvery."
        elif plant.medium is GrowingMedium.clay_pebbles_reservoir:
            method = WateringMethod.reservoir_refill
            text = "Refill the reservoir to a third with dilute nutrients; flush it monthly."
        elif plant.medium is GrowingMedium.water_culture:
            method = WateringMethod.water_change
            text = "Change or top up the water."
        elif plant.drainage is Drainage.no:
            method = WateringMethod.measured_small
            lo = hi = amount_ml(volume, k.NO_DRAINAGE_FRACTION, factor)
            text = f"About {lo} ml{suffix}, poured slowly in small amounts."
            notes.append(
                _note("no_drainage", "This pot has no drainage hole: see its standing risk.")
            )
        else:
            lo = amount_ml(volume, k.AMOUNT_FRACTION[0], factor)
            hi = amount_ml(volume, k.AMOUNT_FRACTION[1], factor)
            if profile.crown_rot_prone:
                method = WateringMethod.bottom
                text = (
                    f"About {lo}–{hi} ml{suffix}, water from below: "
                    "stand the pot in water for 15 minutes, then drain."
                )
            else:
                method = WateringMethod.soak_and_drain
                text = f"About {lo}–{hi} ml{suffix}, soak and drain."
            if plant.drainage is Drainage.unknown:
                # a pot that may have no drainage is never tuned up (rule 2b)
                small = round_half_up(
                    k.NO_DRAINAGE_FRACTION * sensitivity * min(learned, 1.0) * volume
                )
                notes.insert(
                    0,
                    _note(
                        "drainage_unknown",
                        f"If the pot has no drainage hole, give only about {small} ml.",
                    ),
                )
        empty_saucer = bool(plant.saucer) and method in (
            WateringMethod.soak_and_drain,
            WateringMethod.bottom,
            WateringMethod.bark_soak,
        )
        if empty_saucer:
            notes.append(_note("saucer", "Empty the saucer after 15 minutes."))
        if profile.water_quality_sensitive:
            notes.append(
                _note("water_quality", "Use rainwater or filtered water at room temperature.")
            )
        if await self.pests.has_gnats(plant_id):
            notes.append(_note("fungus_gnats", GNAT_NOTE))
        return Technique(
            plant_id=plant_id,
            method=method,
            key=f"technique.{method.value}",
            amount_min_ml=lo,
            amount_max_ml=hi,
            amount_is_estimate=estimate and lo is not None,
            empty_saucer=empty_saucer,
            text=text,
            notes=tuple(notes),
            amount_factor=round(learned, 2),
            amount_note=_amount_note(learned),
        )
