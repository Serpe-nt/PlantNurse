"""How to water: amounts, method and notes (care-advisor.md section 3)."""

from __future__ import annotations

import math

from plantnurse.care import constants as k
from plantnurse.care.copy import CARE
from plantnurse.care.deps import Deps
from plantnurse.care.pests import Pests
from plantnurse.care.risks import pot_diameter
from plantnurse.care.store import Store
from plantnurse.domain.care_advisor import Technique, TechniqueNote
from plantnurse.domain.enums import (
    CareKind,
    Drainage,
    GrowingMedium,
    Language,
    RiskCloseReason,
    StandingRiskKind,
    WateringMethod,
)
from plantnurse.domain.ids import PlantId
from plantnurse.i18n import labelled_estimate

LEARNED_KINDS = (StandingRiskKind.dries_too_fast, StandingRiskKind.chronically_wet)


def round_half_up(value: float) -> int:
    return math.floor(value + 0.5)


def amount_ml(volume: float, fraction: float, factor: float = 1.0) -> int:
    step = k.AMOUNT_STEP_ML
    return max(step, round_half_up(volume * fraction * factor / step) * step)


def _note(name: str, text: str) -> TechniqueNote:
    return TechniqueNote(key=f"technique.note.{name}", text=text)


def _amount_note(learned: float, lang: Language) -> str | None:
    p = round_half_up(abs(learned - 1) * 100)
    if p < 1:
        return None
    return CARE.t(lang, "technique.amount_up" if learned > 1 else "technique.amount_down", p=p)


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

    async def technique_for(self, plant_id: PlantId, lang: Language = Language.en) -> Technique:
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
        t = CARE.t
        notes: list[TechniqueNote] = []
        lo: int | None = None
        hi: int | None = None
        if plant.medium is GrowingMedium.bark:
            method = WateringMethod.bark_soak
            text = t(lang, "technique.bark_soak")
        elif plant.medium is GrowingMedium.clay_pebbles_reservoir:
            method = WateringMethod.reservoir_refill
            text = t(lang, "technique.reservoir_refill")
        elif plant.medium is GrowingMedium.water_culture:
            method = WateringMethod.water_change
            text = t(lang, "technique.water_change")
        elif plant.drainage is Drainage.no:
            method = WateringMethod.measured_small
            lo = hi = amount_ml(volume, k.NO_DRAINAGE_FRACTION, factor)
            amount = t(lang, "technique.one_ml", n=lo)
            text = t(
                lang,
                "technique.measured_small",
                amount=labelled_estimate(lang, amount) if estimate else amount,
            )
            notes.append(_note("no_drainage", t(lang, "technique.note.no_drainage")))
        else:
            lo = amount_ml(volume, k.AMOUNT_FRACTION[0], factor)
            hi = amount_ml(volume, k.AMOUNT_FRACTION[1], factor)
            # a small pot floors both ends to one step: say one amount, not "50-50"
            amount = (
                t(lang, "technique.one_ml", n=lo)
                if lo == hi
                else t(lang, "technique.range_ml", lo=lo, hi=hi)
            )
            if estimate:
                amount = labelled_estimate(lang, amount)
            if profile.crown_rot_prone:
                method = WateringMethod.bottom
            else:
                method = WateringMethod.soak_and_drain
            text = t(lang, f"technique.{method.value}", amount=amount)
            if plant.drainage is Drainage.unknown:
                # a pot that may have no drainage is never tuned up (rule 2b)
                small = round_half_up(
                    k.NO_DRAINAGE_FRACTION * sensitivity * min(learned, 1.0) * volume
                )
                notes.insert(
                    0,
                    _note(
                        "drainage_unknown",
                        t(
                            lang,
                            "technique.note.drainage_unknown",
                            amount=t(lang, "technique.one_ml", n=small),
                        ),
                    ),
                )
        empty_saucer = bool(plant.saucer) and method in (
            WateringMethod.soak_and_drain,
            WateringMethod.bottom,
            WateringMethod.bark_soak,
        )
        if empty_saucer:
            notes.append(_note("saucer", t(lang, "technique.note.saucer")))
        if profile.water_quality_sensitive:
            notes.append(_note("water_quality", t(lang, "technique.note.water_quality")))
        if await self.pests.has_gnats(plant_id):
            notes.append(_note("fungus_gnats", t(lang, "gnat_note")))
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
            amount_note=_amount_note(learned, lang),
        )
