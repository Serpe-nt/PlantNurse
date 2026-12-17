"""Standing risks: triggers, opening, closing, dismissal (care-advisor.md section 2)."""

from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from plantnurse.care import constants as k
from plantnurse.care.deps import Deps
from plantnurse.care.pests import Pests
from plantnurse.care.store import Store
from plantnurse.care.wording import RISK_TEXT
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.care_advisor import StandingRisk, TriggerFact
from plantnurse.domain.enums import (
    CareKind,
    Drainage,
    GrowingMedium,
    ReadingLevel,
    RiskCloseReason,
    StandingRiskKind,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskState,
)
from plantnurse.domain.errors import NotAvailable, NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import DiagnosisId, PlantId, RiskId
from plantnurse.domain.light_weather import growing_start
from plantnurse.domain.presets import POT_DIAMETER_CM
from plantnurse.domain.services import Plant

K = StandingRiskKind
SOIL_LIKE = (GrowingMedium.soil, GrowingMedium.unknown)
# media a kind can apply to (care-advisor.md 2.1): bark and reservoir never get chronically_wet,
# reservoir and water culture never get dries_too_fast or no_drainage
MEDIA: dict[StandingRiskKind, tuple[GrowingMedium, ...]] = {
    K.chronically_wet: SOIL_LIKE,
    K.dries_too_fast: (*SOIL_LIKE, GrowingMedium.bark),
    K.no_drainage: (*SOIL_LIKE, GrowingMedium.bark),
}
DIAGNOSIS_ONLY_CLOSE = (
    K.chronically_wet,
    K.dries_too_fast,
)  # a diagnosis-noticed one closes by dismissal only


@dataclass(frozen=True)
class Judgement:
    holds: bool | None  # True opens, False is "known false", None leaves things as they are
    facts: tuple[TriggerFact, ...] = ()


def fact(name: str, value: object) -> TriggerFact:
    return TriggerFact(name=name, value=f"{value:g}" if isinstance(value, float) else str(value))


def pot_diameter(plant: Plant) -> float | None:
    return plant.pot_diameter_cm or POT_DIAMETER_CM.get(plant.pot_size)


class Risks:
    def __init__(self, deps: Deps, store: Store, pests: Pests) -> None:
        self.d = deps
        self.s = store
        self.pests = pests
        self._lock = asyncio.Lock()

    # -- triggers ------------------------------------------------------------------------------
    async def judge(self, plant: Plant, kind: StandingRiskKind) -> Judgement:
        method = getattr(self, f"_j_{kind.value}")
        result: Judgement = await method(plant)
        return result

    async def _j_no_drainage(self, plant: Plant) -> Judgement:
        if plant.medium not in MEDIA[K.no_drainage]:
            return Judgement(False)
        if plant.drainage is Drainage.unknown:
            return Judgement(None)
        return Judgement(plant.drainage is Drainage.no, (fact("drainage", plant.drainage.value),))

    async def _j_pot_too_large(self, plant: Plant) -> Judgement:
        d = pot_diameter(plant)
        width = plant.placement.canopy_width_m if plant.placement is not None else None
        if d is None or width is None:
            return Judgement(None)
        canopy = round(width * 100, 1)
        holds = d > k.POT_TOO_LARGE_RATIO * canopy and d - canopy >= k.POT_TOO_LARGE_MARGIN_CM
        return Judgement(
            holds, (fact("canopy_width_cm", canopy), fact("pot_diameter_cm", float(d)))
        )

    async def _light(self, plant: Plant, kind: StandingRiskKind) -> Judgement:
        light = self.d.light
        if light is None:
            return Judgement(None)
        profile = await self.d.profile(plant)
        try:
            basis = await light.light_risk_basis(
                plant.id, profile.light_class, profile.sun_tolerance
            )
        except NotAvailable:
            return Judgement(None)
        facts: tuple[TriggerFact, ...]
        if kind is K.too_dark:
            facts = (
                fact("growing_season_dli", round(basis.growing_season_dli, 2)),
                fact("survival_min", basis.survival_min),
            )
        else:
            facts = (
                fact(
                    "scorch_trigger", basis.scorch_trigger.value if basis.scorch_trigger else "none"
                ),
            )
        return Judgement(kind in basis.risks, facts)

    async def _j_too_dark(self, plant: Plant) -> Judgement:
        return await self._light(plant, K.too_dark)

    async def _j_scorch_risk(self, plant: Plant) -> Judgement:
        return await self._light(plant, K.scorch_risk)

    async def _j_radiator(self, plant: Plant) -> Judgement:
        if not plant.near_radiator:
            return Judgement(False)
        weather = self.d.weather
        if weather is None:
            return Judgement(None)
        try:
            season = await weather.heating_season()
        except NotAvailable:
            return Judgement(None)
        return Judgement(season.on, (fact("near_radiator", "yes"),))

    async def _j_cold_draught(self, plant: Plant) -> Judgement:
        place = plant.placement
        if plant.outdoor:
            return Judgement(False)
        if place is None or place.x_m is None or place.y_m is None:
            return Judgement(None)  # an unknown position never closes a risk (care-advisor.md §2.2)
        near = [
            w
            for w in await self.d.inventory.nearest_windows(plant.id)
            if w.room_id == place.room_id
            and w.opens_for_airing
            and w.distance_m <= k.COLD_DRAUGHT_RADIUS_M
        ]
        if not near:
            return Judgement(False)
        weather = self.d.weather
        if weather is None:
            return Judgement(None)
        try:
            hours = await weather.forecast(k.COLD_DRAUGHT_HORIZON_H)
        except NotAvailable:
            return Judgement(None)
        temps = [h.temperature_c for h in hours if h.temperature_c is not None]
        if not temps:
            return Judgement(None)
        low = min(temps)
        facts = (fact("window_id", near[0].window_id), fact("forecast_min_c", float(low)))
        return Judgement(low <= k.COLD_DRAUGHT_MAX_C, facts)

    async def _j_species_unknown(self, plant: Plant) -> Judgement:
        return Judgement(plant.species_key is None)

    async def _j_outgrown_pot(self, plant: Plant) -> Judgement:
        if plant.medium is GrowingMedium.water_culture:
            return Judgement(False)
        d = pot_diameter(plant)
        height = plant.plant_height_cm
        if d is None or height is None:
            return Judgement(None)
        facts = (fact("plant_height_cm", float(height)), fact("pot_diameter_cm", float(d)))
        return Judgement(height > k.OUTGROWN_POT_RATIO * d, facts)

    async def _repotted_since(self, plant_id: PlantId, opened_at: datetime) -> bool:
        """A non-voided repot that happened on or after the household-local day the risk opened.

        A repot logged today with an earlier date does not count (owner decision 2026-12-14).
        """
        zone = await self.d.zone()
        day = opened_at.astimezone(zone).date()
        start = datetime.combine(day, time.min, zone)
        return any(
            e.kind is CareKind.repot and e.happened_at.astimezone(zone).date() >= day
            for e in await self.d.care.entries(plant_id, since=start)
        )

    async def _diagnosis_hold_active(self, hold: object) -> bool:
        """The dated hold of a dismissed diagnosis-noticed risk (rule 6): 90 days from the dismissal."""
        if not isinstance(hold, dict) or "dismissed_on" not in hold:
            return False
        until = date.fromisoformat(str(hold["dismissed_on"])) + timedelta(
            days=k.DIAGNOSIS_DISMISSAL_HOLD_DAYS
        )
        return await self.d.today() < until

    async def _hold_valid(self, plant_id: PlantId, hold: object) -> bool:
        """A repot hold stands while its repot entry is not voided; an undone repot lets the risk reopen."""
        if isinstance(hold, dict) and "dismissed_on" in hold:
            return await self._diagnosis_hold_active(hold)
        if not isinstance(hold, dict) or "repot_after" not in hold:
            return True  # a dismissal hold
        return await self._repotted_since(
            plant_id, datetime.fromisoformat(str(hold["repot_after"]))
        )

    async def _j_new_to_home(self, plant: Plant) -> Judgement:
        on = plant.new_to_home_on
        if on is None:
            return Judgement(False)
        today = await self.d.today()
        return Judgement(
            today < on + timedelta(days=k.NEW_TO_HOME_DAYS),
            (fact("new_to_home_on", on.isoformat()),),
        )

    async def _cycles(self, plant_id: PlantId, limit: int) -> list[Any]:
        """(history, estimate) pairs, newest first."""
        estimates = {
            e.watering_id: e for e in await self.d.engine.cycle_estimates(plant_id, limit=limit)
        }
        out = []
        for history in await self.d.care.cycles(plant_id, limit=limit):
            est = estimates.get(history.watering.id)
            if est is not None:
                out.append((history, est))
        return out

    async def _j_chronically_wet(self, plant: Plant) -> Judgement:
        if plant.medium not in MEDIA[K.chronically_wet]:
            return Judgement(False)
        zone = await self.d.zone()
        today = await self.d.today()
        reached = []
        for history, est in await self._cycles(plant.id, 6):
            end = history.next_watering
            due = est.estimated_ready_on
            if (end is not None and end.happened_at.astimezone(zone).date() >= due) or (
                end is None and today >= due
            ):
                wet = any(
                    r.level is ReadingLevel.wet and r.happened_at.astimezone(zone).date() >= due
                    for r in history.readings
                )
                reached.append(wet)
        if not reached:
            return Judgement(None)
        if not reached[0]:
            return Judgement(False)
        if len(reached) >= k.CHRONICALLY_WET_CYCLES and all(reached[: k.CHRONICALLY_WET_CYCLES]):
            return Judgement(True, (fact("wet_cycles", k.CHRONICALLY_WET_CYCLES),))
        return Judgement(None)

    async def _j_dries_too_fast(self, plant: Plant) -> Judgement:
        if plant.medium not in MEDIA[K.dries_too_fast]:
            return Judgement(False)
        zone = await self.d.zone()
        symptoms = [
            s
            for s in await self.d.health.symptoms(plant.id, include_closed=True)
            if s.kind is SymptomKind.drooping
        ]
        cycles = (await self._cycles(plant.id, k.DRIES_FAST_CYCLES))[: k.DRIES_FAST_CYCLES]
        now = self.d.now()
        hits = 0
        for history, est in cycles:
            start = history.watering.happened_at
            end = history.next_watering.happened_at if history.next_watering else now
            early = start + timedelta(days=est.interval_days * k.DRIES_FAST_FRACTION)
            droop = any(
                start <= s.observed_at < end
                and s.observed_at.astimezone(zone).date() < est.estimated_ready_on
                for s in symptoms
            )
            ready = any(r.ready and r.happened_at < early for r in history.readings)
            hits += droop or ready
        return Judgement(hits >= k.DRIES_FAST_NEEDED, (fact("cycles", hits),))

    # -- evaluation ----------------------------------------------------------------------------
    async def evaluate(self, plant_id: PlantId) -> tuple[StandingRisk, ...]:
        async with self._lock:
            plant = await self.d.inventory.plant(plant_id)
            if plant.archived_at is not None:
                return ()
            current = {r.kind: r for r in await self.s.risks_of(plant_id)}
            for kind in StandingRiskKind:
                judgement = await self.judge(plant, kind)
                hold_key = f"dismissed:{plant_id}:{kind.value}"
                risk = current.get(kind)
                if (
                    kind is K.outgrown_pot
                    and risk is not None
                    and await self._repotted_since(plant_id, risk.opened_at)
                ):  # a repot closes it whatever the trigger says (rule 6 hold follows)
                    await self._resolve_by_repot(risk, hold_key)
                    continue
                if judgement.holds is True:
                    hold = await self.d.sget(hold_key)
                    if hold is not None and not await self._hold_valid(plant_id, hold):
                        await self.d.sdel(hold_key)
                        hold = None
                    if risk is None and hold is None:
                        await self._open(plant, kind, judgement.facts)
                    elif risk is not None:
                        await self._ensure_fix(plant, risk)
                elif judgement.holds is False:
                    hold = await self.d.sget(hold_key)
                    if hold is not None and not await self._diagnosis_hold_active(hold):
                        await self.d.sdel(hold_key)  # a diagnosis dismissal outlasts the trigger
                    if risk is not None and not (
                        risk.source_diagnosis_id is not None and kind in DIAGNOSIS_ONLY_CLOSE
                    ):
                        await self._close(risk, plant)
                elif risk is not None:
                    await self._ensure_fix(plant, risk)
            return await self.s.risks_of(plant_id)

    async def open_noticed(
        self, plant_id: PlantId, kinds: tuple[StandingRiskKind, ...], diagnosis_id: DiagnosisId
    ) -> None:
        """Risks a diagnosis noticed (rule 4): trigger is the diagnosis; none duplicated."""
        async with self._lock:
            plant = await self.d.inventory.plant(plant_id)
            if plant.archived_at is not None:
                return
            open_kinds = {r.kind for r in await self.s.risks_of(plant_id)}
            for kind in kinds:
                if kind is K.outgrown_pot or kind in open_kinds:
                    continue  # outgrown_pot is measured only (rule 4)
                if plant.medium not in MEDIA.get(kind, tuple(GrowingMedium)):
                    continue  # a kind the medium never gets: no diagnosis can open it (2.1)
                hold = await self.d.sget(f"dismissed:{plant_id}:{kind.value}")
                if hold is None or not await self._hold_valid(plant_id, hold):
                    await self._open(
                        plant, kind, (fact("diagnosis_id", int(diagnosis_id)),), diagnosis_id
                    )

    async def _open(
        self,
        plant: Plant,
        kind: StandingRiskKind,
        facts: tuple[TriggerFact, ...],
        diagnosis_id: DiagnosisId | None = None,
    ) -> StandingRisk | None:
        risk = await self.s.open_risk(plant.id, kind, facts, diagnosis_id)
        if risk is None:
            return None
        return await self._ensure_fix(plant, risk)

    async def _ensure_fix(self, plant: Plant, risk: StandingRisk) -> StandingRisk:
        """One fix occurrence per open risk; a risk whose fix was lost to a crash gets it now."""
        if risk.fix_occurrence_id is not None:
            return risk
        if risk.kind is K.new_to_home:
            fix = await self.pests.ensure_watch(plant)
        else:
            due = await self.d.today()
            if risk.kind is K.outgrown_pot:  # repotting waits for spring
                due = growing_start(due, await self.d.dark_months())
            fix = (
                await self.d.occurrence(
                    plant.id,
                    TaskKind.risk_fix,
                    TaskOrigin.risk_fix,
                    due,
                    f"care:risk_fix:{risk.risk_id}",
                    source_ref=f"risk:{risk.risk_id}",
                    payload={"risk_kind": risk.kind.value, "text": RISK_TEXT[risk.kind][1]},
                )
            ).id
        if fix is None:
            return risk
        await self.s.set_fix(risk.risk_id, fix)
        return risk.model_copy(update={"fix_occurrence_id": fix})

    async def _resolve_by_repot(self, risk: StandingRisk, hold_key: str) -> None:
        """A repot after the risk opened closes it `resolved` and holds it closed while the trigger holds."""
        await self._cancel_fix(risk)
        await self.d.sset(
            hold_key, {"risk_id": int(risk.risk_id), "repot_after": risk.opened_at.isoformat()}
        )
        await self.s.close_risk(risk.risk_id, RiskCloseReason.resolved)

    async def _cancel_fix(self, risk: StandingRisk) -> RiskCloseReason:
        """Cancel a still-open fix occurrence; the reason tells whether it was completed first."""
        if risk.kind is K.new_to_home:  # its fix is the pest watch: it ends with the risk
            await self.pests.end_watch(risk.plant_id)
        if risk.fix_occurrence_id is None:
            return RiskCloseReason.condition_gone
        occ = await self.d.tasks.get(risk.fix_occurrence_id)
        if occ.state is TaskState.done:
            return RiskCloseReason.resolved
        if occ.state in (TaskState.open, TaskState.snoozed) and risk.kind is not K.new_to_home:
            await self.d.tasks.cancel(SYSTEM, occ.id, reason="risk_closed")
        return RiskCloseReason.condition_gone

    async def _close(self, risk: StandingRisk, plant: Plant | None = None) -> StandingRisk:
        reason = await self._cancel_fix(risk)
        return await self.s.close_risk(risk.risk_id, reason)

    async def close_all_of(self, plant_id: PlantId) -> None:
        """An archived plant: its open risks close with condition_gone (archive cancelled the occurrences)."""
        async with self._lock:
            for risk in await self.s.risks_of(plant_id):
                await self.s.close_risk(risk.risk_id, RiskCloseReason.condition_gone)

    # -- dismissal -----------------------------------------------------------------------------
    async def dismiss(self, actor: Actor, risk_id: RiskId, reason: str) -> StandingRisk:
        if not actor.is_admin:
            raise PermissionDenied("dismiss_risk", actor.kind)
        risk = await self.s.risk(risk_id)
        if risk is None:
            raise NotFound("risk", risk_id)
        text = reason.strip()
        if not 1 <= len(text) <= k.DISMISSAL_REASON_MAX:
            raise ValidationFailed("reason", "length")
        if risk.closed_at is not None:
            return risk
        async with self._lock:
            await self._cancel_fix(risk)
            hold: dict[str, Any] = {"risk_id": int(risk_id)}
            if risk.source_diagnosis_id is not None:
                hold["dismissed_on"] = (await self.d.today()).isoformat()
            await self.d.sset(f"dismissed:{risk.plant_id}:{risk.kind.value}", hold)
            return await self.s.close_risk(
                risk_id, RiskCloseReason.dismissed, closed_by=actor.member_id, note=text
            )


__all__ = ["Judgement", "Risks", "math"]
