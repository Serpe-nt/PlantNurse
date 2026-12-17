# ruff: noqa: RUF001  (the normative strings of care-advisor.md use en dashes)
"""In-memory fake of the CareAdvisor protocol (care-advisor.md), plus its arrange helper.

The fake models what the conformance suite checks and what the engine fake consumes: the normative
check wording, technique, standing risks that depend only on plant facts (no_drainage,
pot_too_large, species_unknown, new_to_home, and any risk a diagnosis notices), dismissal with its
hold, pest protocols (start and next round), recovery episodes, upgrade suggestions, the monthly
report and its announcement. It does not model light, weather, the estimator or the AI: too_dark,
scorch_risk, radiator, cold_draught, chronically_wet and dries_too_fast open only from a
diagnosis; best_spot answers not_available. It does not model photo requests (progress or risk
photos): no conformance case may expect one. Events are applied when the test calls settle() (the
arrange helper does), which stands in for the subscribers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from plantnurse.clock import ManualClock, local_date
from plantnurse.config import DEFAULTS
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.care_advisor import (
    BestSpotAdvice,
    CheckAnswer,
    CheckWording,
    MonthlyReport,
    PestProtocolView,
    PlanStepView,
    PlanView,
    RecoveryEpisode,
    ReportNotice,
    ReportPlant,
    ReportRisk,
    ReportStatusChange,
    RoomPattern,
    StandingRisk,
    Technique,
    TechniqueNote,
    TriggerFact,
    UpgradeSuggestion,
)
from plantnurse.domain.enums import (
    BestSpotOutcome,
    CareKind,
    CheckKind,
    DiagnosisAction,
    Drainage,
    GrowingMedium,
    HealthLogKind,
    HeightPreset,
    IssueKey,
    Language,
    ObservationKind,
    PestPhase,
    PestType,
    PlanKind,
    PlantStatus,
    PositiveSign,
    PotSize,
    ProtocolKind,
    ProtocolState,
    ReadingLevel,
    ReadingMeaning,
    ReportTrend,
    RescueState,
    RiskCloseReason,
    Role,
    StandingRiskKind,
    StatusSource,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    UnavailableReason,
    WateringMethod,
    WateringSensitivity,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import (
    DiagnosisId,
    MemberId,
    OccurrenceId,
    PlantId,
    ProtocolId,
    RiskId,
    RoomId,
    SpeciesKey,
)
from plantnurse.domain.light_weather import fallback_dark_months, growing_start
from plantnurse.domain.presets import POT_DIAMETER_CM
from plantnurse.domain.services import (
    CareEntry,
    CareInput,
    CompletionInput,
    DiagnosisCause,
    DiagnosisContent,
    NewOccurrence,
    NewPlant,
    Plant,
    PlantFactsUpdate,
    UndoTarget,
)
from tests.fakes.engine import GENERIC_PROFILE, FakeEngine, FakeEngineArrange, ProfileBook
from tests.fakes.lang import mark
from tests.fakes.services import FakeServices, logged, round_half_up

# starting values (care-advisor.md section 10), kept in one place as the real package does
POT_RATIO = 2.0
POT_MARGIN_CM = 10.0
NEW_TO_HOME_DAYS = 14
HOLD_IN_PLACE_DAYS = 14
UNKNOWN_POT_CM = 15.0
AMOUNT_FRACTION = (0.15, 0.25)
NO_DRAINAGE_FRACTION = 0.10
WATERING_FACTOR = {"moisture_loving": 1.2, "average": 1.0, "drought_tolerant": 0.8}
AMOUNT_STEP_ML = 50
DIAGNOSIS_HOLD_DAYS = 90  # a dismissed diagnosis-noticed risk stays closed this long (rule 6)
OUTGROWN_RATIO = 3.0  # plant height over pot diameter (owner decision 2026-12-13)
AMOUNT_UP, AMOUNT_DOWN = 1.15, 0.85  # learned amount per dries_too_fast / chronically_wet
AMOUNT_CLAMP = (0.5, 1.5)
PEST_SERIES: dict[PestType, tuple[int, int]] = {  # rounds, days apart (lower bound)
    PestType.spider_mites: (3, 5),
    PestType.mealybug: (4, 7),
    PestType.scale: (4, 7),
    PestType.thrips: (4, 5),
    PestType.aphids: (3, 5),
    PestType.fungus_gnats: (0, 0),
    PestType.other: (3, 7),
}
RISK_ORDER = list(StandingRiskKind)
MODELLED = (
    StandingRiskKind.no_drainage,
    StandingRiskKind.pot_too_large,
    StandingRiskKind.species_unknown,
    StandingRiskKind.new_to_home,
    StandingRiskKind.outgrown_pot,
)
RISK_TEXT: dict[StandingRiskKind, tuple[str, str]] = {
    StandingRiskKind.outgrown_pot: (
        "The plant is more than three times as tall as its pot is wide, so the roots have likely filled the pot (estimate).",
        "Repot into a pot about 2–5 cm wider in spring, when it starts growing again.",
    ),
    StandingRiskKind.no_drainage: (
        "Water cannot drain out of this pot, so the roots can sit in water.",
        "Repot into a pot with a drainage hole, or water in small measured amounts.",
    ),
    StandingRiskKind.pot_too_large: (
        "The pot is much larger than the plant, so the soil stays wet for long (estimate).",
        "Repot into a pot about 2–5 cm wider than the root ball at the next repot.",
    ),
    StandingRiskKind.too_dark: (
        "Even in the brightest months this spot gets less light than the plant needs to survive (estimate).",
        "Move it to a brighter spot; see Light for where.",
    ),
    StandingRiskKind.scorch_risk: (
        "Strong direct sun here can burn the leaves (estimate).",
        "Move it back from the window or shade it at midday; see Light.",
    ),
    StandingRiskKind.radiator: (
        "It stands next to a radiator during the heating season: hot, dry air.",
        "Move it at least a metre away from the radiator until spring.",
    ),
    StandingRiskKind.cold_draught: (
        "Frost is forecast and a window that is opened for airing is close by (estimate).",
        "Keep that window closed or move the plant away from it while it is freezing.",
    ),
    StandingRiskKind.species_unknown: (
        "The species is unknown, so care uses cautious general rules.",
        "Send a clear photo or type its name to identify it.",
    ),
    StandingRiskKind.chronically_wet: (
        "The soil was still wet at the due day in two cycles in a row (estimate).",
        "Check drainage and pot size; water only when the check says dry.",
    ),
    StandingRiskKind.dries_too_fast: (
        "The soil dried out early twice in recent cycles (estimate).",
        "Check whether the pot is too small or the spot too hot; a larger pot may help.",
    ),
    StandingRiskKind.new_to_home: (
        "New plants can bring pests with them.",
        "Keep it a little apart and check it for pests at one and two weeks.",
    ),
}
ESTIMATE_KINDS = {
    StandingRiskKind.pot_too_large,
    StandingRiskKind.too_dark,
    StandingRiskKind.scorch_risk,
    StandingRiskKind.cold_draught,
    StandingRiskKind.chronically_wet,
    StandingRiskKind.dries_too_fast,
    StandingRiskKind.outgrown_pot,
}

# -- check wording (normative strings, care-advisor.md section 4) ---------------------------------


def _answers(
    rows: list[tuple[ReadingLevel, ReadingMeaning, str, str | None]],
) -> tuple[CheckAnswer, CheckAnswer, CheckAnswer]:
    a, b, c = (
        CheckAnswer(level=lv, meaning=m, label=label, not_yet_label=nyl)
        for lv, m, label, nyl in rows
    )
    return a, b, c


_L = ReadingLevel
_M = ReadingMeaning
_WET = (_L.wet, _M.veto, "Wet", "Not yet: wet")
ROWS: dict[CheckKind, tuple[str, str, tuple[CheckAnswer, CheckAnswer, CheckAnswer]]] = {
    CheckKind.top_2cm: (
        "Top 2 cm",
        "How does the top 2 cm of soil feel?",
        _answers(
            [
                (_L.dry, _M.ready, "Dry", None),
                (_L.still_moist, _M.not_ready, "Still moist", "Not yet: still moist"),
                _WET,
            ]
        ),
    ),
    CheckKind.finger_depth: (
        "A finger deep",
        "How does the soil feel a finger deep (the top third of the pot)?",
        _answers(
            [
                (_L.dry, _M.ready, "Dry", None),
                (_L.moist, _M.not_ready, "Moist", "Not yet: moist"),
                _WET,
            ]
        ),
    ),
    CheckKind.whole_pot: (
        "Whole pot",
        "Is the soil dry all the way to the bottom of the pot?",
        _answers(
            [
                (_L.dry_through, _M.ready, "Dry through", None),
                (_L.moist_below, _M.not_ready, "Moist below", "Not yet: moist below"),
                _WET,
            ]
        ),
    ),
    CheckKind.bark_weight: (
        "Pot weight and roots",
        "How heavy is the pot, and what colour are the roots?",
        _answers(
            [
                (_L.light_silvery, _M.ready, "Light and silvery", None),
                (
                    _L.heavy_or_green,
                    _M.not_ready,
                    "Still heavy or green",
                    "Not yet: still heavy or green",
                ),
                _WET,
            ]
        ),
    ),
    CheckKind.reservoir: (
        "Reservoir",
        "How full is the reservoir?",
        _answers(
            [
                (_L.empty, _M.ready, "Empty", None),
                (_L.low, _M.ready, "Low", None),
                (_L.fine, _M.veto, "Fine", "Not yet: reservoir fine"),
            ]
        ),
    ),
}
GNAT_NOTE = "Fungus gnats: let the top 2–3 cm dry before watering."


def check_kind_of(
    medium: GrowingMedium, sensitivity: WateringSensitivity | None
) -> CheckKind | None:
    if medium is GrowingMedium.water_culture:
        return None
    if medium is GrowingMedium.bark:
        return CheckKind.bark_weight
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return CheckKind.reservoir
    return {
        WateringSensitivity.moisture_loving: CheckKind.top_2cm,
        WateringSensitivity.drought_tolerant: CheckKind.whole_pot,
    }.get(sensitivity, CheckKind.finger_depth)  # type: ignore[arg-type]


def method_hint(kind: CheckKind, diameter: float | None) -> str:
    if kind in (CheckKind.top_2cm, CheckKind.finger_depth):
        if diameter is None:
            return "Use a finger, or a wooden skewer in a deep pot."
        if diameter < 12:
            return "Use a finger."
        if diameter <= 25:
            return "Use a wooden skewer."
        return "Use a wooden skewer, or lift the pot."
    return {
        CheckKind.whole_pot: "Push a wooden skewer to the bottom, or lift the pot.",
        CheckKind.bark_weight: "Lift the pot and look at the roots through the clear pot.",
        CheckKind.reservoir: "Look at the water level indicator.",
    }[kind]


def wording_for(
    medium: GrowingMedium,
    sensitivity: WateringSensitivity | None,
    pot_diameter_cm: float | None,
    note: str | None = None,
) -> CheckWording | None:
    kind = check_kind_of(medium, sensitivity)
    if kind is None:
        return None
    short, question, answers = ROWS[kind]
    return CheckWording(
        check_kind=kind,
        key=f"check.{kind.value}",
        short=short,
        question=question,
        answers=answers,
        method_hint=method_hint(kind, pot_diameter_cm),
        note=note,
    )


def amount_ml(volume: float, fraction: float, factor: float = 1.0) -> int:
    return max(
        AMOUNT_STEP_ML, round_half_up(volume * fraction * factor / AMOUNT_STEP_ML) * AMOUNT_STEP_ML
    )


def amount_note(a: float) -> str | None:
    p = round_half_up(abs(a - 1) * 100)
    if p < 1:
        return None
    if a > 1:
        return f"Amount tuned up {p}%: it dried out early before."
    return f"Amount tuned down {p}%: the soil stayed wet too long."


def date_text(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


@dataclass
class _Protocol:
    id: ProtocolId
    plant_id: PlantId
    kind: ProtocolKind
    started_at: datetime
    state: ProtocolState = ProtocolState.active
    pest_type: PestType | None = None
    series: int = 1
    rounds_total: int = 0
    rounds_done: int = 0
    next_due_on: date | None = None
    clean: int = 0
    phase: PestPhase = PestPhase.rounds
    rescue: RescueState = RescueState.not_requested
    suggested: UpgradeSuggestion | None = None
    second_opinion_at: datetime | None = None
    rounds: dict[int, OccurrenceId] = field(default_factory=dict)


@logged("CareAdvisor")
class FakeCareAdvisor:
    """CareAdvisor over the shared store (see the module docstring)."""

    def __init__(self, services: FakeServices, engine: FakeEngine, profiles: ProfileBook) -> None:
        self.sv = services
        self.s = services.store
        self.engine = engine
        self.profiles = profiles
        self.risks: dict[RiskId, StandingRisk] = {}
        self.protocols: dict[ProtocolId, _Protocol] = {}
        self.holds: set[tuple[PlantId, StandingRiskKind]] = set()
        self.repot_holds: dict[
            PlantId, datetime
        ] = {}  # outgrown_pot closed by a repot: when it opened
        # dismissal of a diagnosis-noticed risk: held DIAGNOSIS_HOLD_DAYS from this date, any kind
        self.diagnosis_holds: dict[tuple[PlantId, StandingRiskKind], date] = {}
        self.reports: dict[str, MonthlyReport] = {}
        self.announced: set[str] = set()
        self.seen: set[tuple[str, MemberId]] = set()
        self._cursor = 0
        self.arranged_patterns: list[RoomPattern] = []  # room patterns are arranged, never computed

    # -- helpers -----------------------------------------------------------------------------------

    async def _dark_months(self) -> tuple[int, ...]:
        """The household's dark months (the fake has no weather): latitude fallback."""
        loc = self.s.location
        return fallback_dark_months(loc.latitude if loc is not None else None)

    def _diagnosis_held(self, plant_id: PlantId, kind: StandingRiskKind) -> bool:
        since = self.diagnosis_holds.get((plant_id, kind))
        return since is not None and self.s.today() < since + timedelta(days=DIAGNOSIS_HOLD_DAYS)

    async def _profile(self, plant: Plant) -> Any:
        key = plant.species_key
        found = await self.profiles.get(key) if key is not None else None
        return found if found is not None else GENERIC_PROFILE

    async def _class_of(self, plant_id: PlantId) -> WateringSensitivity | None:
        return await self.engine.class_of(plant_id)

    def _diameter(self, plant: Plant) -> float | None:
        return plant.pot_diameter_cm or POT_DIAMETER_CM.get(plant.pot_size)

    def _open_of(self, plant_id: PlantId) -> list[StandingRisk]:
        rows = [r for r in self.risks.values() if r.plant_id == plant_id and r.closed_at is None]
        return sorted(rows, key=lambda r: (RISK_ORDER.index(r.kind), r.opened_at, r.risk_id))

    def _active_protocol(self, plant_id: PlantId, kind: ProtocolKind) -> _Protocol | None:
        return next(
            (
                p
                for p in sorted(self.protocols.values(), key=lambda p: p.id)
                if p.plant_id == plant_id and p.kind is kind and p.state is ProtocolState.active
            ),
            None,
        )

    async def _window(
        self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due: date
    ) -> NewOccurrence:
        w = await self.engine.window_for(kind, origin, plant_id, due)
        return NewOccurrence(
            plant_id=plant_id,
            kind=kind,
            origin=origin,
            due_on=due,
            earliest_on=w.earliest_on,
            latest_on=w.latest_on,
            idempotency_key="",
        )

    async def _create(
        self,
        kind: TaskKind,
        origin: TaskOrigin,
        plant_id: PlantId,
        due: date,
        key: str,
        source_ref: str,
        payload: dict[str, Any],
    ) -> OccurrenceId:
        base = await self._window(kind, origin, plant_id, due)
        occ = await self.sv.tasks.create(
            SYSTEM,
            base.model_copy(
                update={"idempotency_key": key, "source_ref": source_ref, "payload": payload}
            ),
        )
        return occ.id

    def _start_protocol(self, plant_id: PlantId, kind: ProtocolKind, **fields: Any) -> _Protocol:
        s = self.s
        proto = _Protocol(
            id=ProtocolId(s.next_id("protocol")),
            plant_id=plant_id,
            kind=kind,
            started_at=s.now(),
            **fields,
        )
        self.protocols[proto.id] = proto
        s.emit(
            ev.CareProtocolStartedEvent,
            protocol_id=proto.id,
            plant_id=plant_id,
            kind=kind,
            pest_type=proto.pest_type,
        )
        return proto

    def _end_protocol(self, proto: _Protocol, state: ProtocolState) -> None:
        proto.state = state
        self.s.emit(
            ev.CareProtocolEndedEvent,
            protocol_id=proto.id,
            plant_id=proto.plant_id,
            kind=proto.kind,
            state=state,
        )

    # -- standing risks ----------------------------------------------------------------------------

    def _trigger(
        self, plant: Plant, kind: StandingRiskKind
    ) -> tuple[bool | None, tuple[TriggerFact, ...]]:
        """(holds, trigger facts): True opens, False closes, None leaves things as they are."""
        today = self.s.today()
        if kind is StandingRiskKind.no_drainage:
            if plant.medium not in (GrowingMedium.soil, GrowingMedium.unknown, GrowingMedium.bark):
                return False, ()
            if plant.drainage is Drainage.unknown:
                return None, ()
            return plant.drainage is Drainage.no, (
                TriggerFact(name="drainage", value=plant.drainage.value),
            )
        if kind is StandingRiskKind.pot_too_large:
            d = self._diameter(plant)
            width = plant.placement.canopy_width_m if plant.placement is not None else None
            if d is None or width is None:
                return None, ()
            c = round(width * 100, 1)
            holds = d > POT_RATIO * c and d - c >= POT_MARGIN_CM
            return holds, (
                TriggerFact(name="canopy_width_cm", value=f"{c:g}"),
                TriggerFact(name="pot_diameter_cm", value=f"{d:g}"),
            )
        if kind is StandingRiskKind.outgrown_pot:
            if plant.medium is GrowingMedium.water_culture:
                return False, ()
            d = self._diameter(plant)
            h = plant.plant_height_cm
            if d is None or h is None:
                return None, ()
            return h > OUTGROWN_RATIO * d, (
                TriggerFact(name="plant_height_cm", value=f"{h:g}"),
                TriggerFact(name="pot_diameter_cm", value=f"{d:g}"),
            )
        if kind is StandingRiskKind.species_unknown:
            return plant.species_key is None, ()
        if kind is StandingRiskKind.new_to_home:
            on = plant.new_to_home_on
            if on is None:
                return False, ()
            return today < on + timedelta(days=NEW_TO_HOME_DAYS), (
                TriggerFact(name="new_to_home_on", value=on.isoformat()),
            )
        return None, ()

    async def _open(
        self,
        plant: Plant,
        kind: StandingRiskKind,
        trigger: tuple[TriggerFact, ...],
        diagnosis_id: DiagnosisId | None = None,
    ) -> StandingRisk:
        s = self.s
        risk_id = RiskId(s.next_id("risk"))
        explanation, fix = RISK_TEXT[kind]
        fix_id: OccurrenceId | None = None
        today = s.today()
        if kind is StandingRiskKind.new_to_home:
            watch = self._active_protocol(plant.id, ProtocolKind.pest_watch)
            if watch is None:
                watch = self._start_protocol(plant.id, ProtocolKind.pest_watch)
                on = plant.new_to_home_on or today
                for n, days in enumerate((7, 14), start=1):
                    oid = await self._create(
                        TaskKind.pest_check,
                        TaskOrigin.pest_protocol,
                        plant.id,
                        on + timedelta(days=days),
                        f"care:pest_watch:{watch.id}:{n}",
                        f"protocol:{watch.id}",
                        {},
                    )
                    watch.rounds[n] = oid
            fix_id = watch.rounds.get(1)
        else:
            due = (
                growing_start(today, await self._dark_months())
                if kind is StandingRiskKind.outgrown_pot
                else today
            )
            fix_id = await self._create(
                TaskKind.risk_fix,
                TaskOrigin.risk_fix,
                plant.id,
                due,
                f"care:risk_fix:{risk_id}",
                f"risk:{risk_id}",
                {"risk_kind": kind.value, "text": fix},
            )
        risk = StandingRisk(
            risk_id=risk_id,
            plant_id=plant.id,
            kind=kind,
            key=f"risk.{kind.value}",
            explanation=explanation,
            fix=fix,
            trigger=trigger,
            is_estimate=kind in ESTIMATE_KINDS or diagnosis_id is not None,
            opened_at=s.now(),
            fix_occurrence_id=fix_id,
            source_diagnosis_id=diagnosis_id,
        )
        self.risks[risk_id] = risk
        s.emit(ev.RiskOpenedEvent, risk_id=risk_id, plant_id=plant.id, kind=kind)
        return risk

    async def _close(
        self,
        risk: StandingRisk,
        reason: RiskCloseReason | None,
        *,
        by: MemberId | None = None,
        note: str | None = None,
    ) -> StandingRisk:
        s = self.s
        fix = (
            s.occurrences.get(risk.fix_occurrence_id)
            if risk.fix_occurrence_id is not None
            else None
        )
        if reason is None:
            reason = (
                RiskCloseReason.resolved
                if fix is not None and fix.state is TaskState.done
                else RiskCloseReason.condition_gone
            )
        if fix is not None and fix.state in (TaskState.open, TaskState.snoozed):
            await self.sv.tasks.cancel(SYSTEM, fix.id, reason="risk_closed")
        if risk.kind is StandingRiskKind.new_to_home:  # the pest watch ends with the risk
            watch = self._active_protocol(risk.plant_id, ProtocolKind.pest_watch)
            if watch is not None:
                for oid in watch.rounds.values():
                    occ = s.occurrences.get(oid)
                    if occ is not None and occ.state in (TaskState.open, TaskState.snoozed):
                        await self.sv.tasks.cancel(SYSTEM, oid, reason="protocol_ended")
                self._end_protocol(watch, ProtocolState.cancelled)
        closed = risk.model_copy(
            update={
                "closed_at": s.now(),
                "close_reason": reason,
                "closed_by": by,
                "close_note": note,
            }
        )
        self.risks[risk.risk_id] = closed
        s.emit(
            ev.RiskClosedEvent,
            risk_id=risk.risk_id,
            plant_id=risk.plant_id,
            kind=risk.kind,
            reason=reason,
        )
        return closed

    async def _standing_risks_en(self, plant_id: PlantId) -> tuple[StandingRisk, ...]:
        self.s.plant(plant_id)
        return tuple(self._open_of(plant_id))

    async def _open_risks_en(self) -> tuple[StandingRisk, ...]:
        out: list[StandingRisk] = []
        for p in sorted(self.s.active_plants(), key=lambda p: p.id):
            out.extend(self._open_of(p.id))
        return tuple(out)

    async def evaluate_risks(self, plant_id: PlantId) -> tuple[StandingRisk, ...]:
        self.s.plant(plant_id)
        plant = self.s.placed(plant_id)
        if plant.archived_at is not None:
            return ()
        for kind in MODELLED:
            holds, trigger = self._trigger(plant, kind)
            current = next((r for r in self._open_of(plant_id) if r.kind is kind), None)
            if (
                current is not None
                and kind is StandingRiskKind.outgrown_pot
                and self._repotted_since(plant_id, current.opened_at)
            ):
                # a repot resolves it and holds it closed while the trigger holds and the repot stands
                self.holds.add((plant_id, kind))
                self.repot_holds[plant_id] = current.opened_at
                await self._close(current, RiskCloseReason.resolved)
                continue
            if holds is True:
                since = self.repot_holds.get(plant_id)
                if (
                    kind is StandingRiskKind.outgrown_pot
                    and since is not None
                    and not self._repotted_since(plant_id, since)
                ):  # the repot was voided: the hold ends and the risk may open again
                    self.holds.discard((plant_id, kind))
                    del self.repot_holds[plant_id]
                if (
                    current is None
                    and (plant_id, kind) not in self.holds
                    and not self._diagnosis_held(plant_id, kind)
                ):
                    await self._open(plant, kind, trigger)
            elif holds is False:
                self.holds.discard((plant_id, kind))  # a diagnosis hold is dated, not discarded
                if kind is StandingRiskKind.outgrown_pot:
                    self.repot_holds.pop(plant_id, None)
                if current is not None:
                    await self._close(current, None)
        return tuple(self._open_of(plant_id))

    async def dismiss_risk(self, actor: Actor, risk_id: RiskId, reason: str) -> StandingRisk:
        if not actor.is_admin:
            raise PermissionDenied("dismiss_risk", actor.kind)
        risk = self.risks.get(risk_id)
        if risk is None:
            raise NotFound("risk", risk_id)
        text = reason.strip()
        if not 1 <= len(text) <= 200:
            raise ValidationFailed("reason", "length")
        if risk.closed_at is not None:
            return risk
        if risk.source_diagnosis_id is not None:
            self.diagnosis_holds[(risk.plant_id, risk.kind)] = self.s.today()
        else:
            self.holds.add((risk.plant_id, risk.kind))
            self.repot_holds.pop(risk.plant_id, None)  # a dismissal hold has no repot behind it
        return await self._close(risk, RiskCloseReason.dismissed, by=actor.member_id, note=text)

    # -- room patterns (section 2.3): the fake returns what a test arranged -------------------------

    async def _room_patterns_en(self, room_id: RoomId | None = None) -> tuple[RoomPattern, ...]:
        found = sorted(self.arranged_patterns, key=lambda p: p.room_id)
        return tuple(p for p in found if room_id is None or p.room_id == room_id)

    # -- technique and check wording ---------------------------------------------------------------

    def _repots(self, plant_id: PlantId) -> list[CareEntry]:
        return [
            e
            for e in self.s.care_entries.values()
            if e.plant_id == plant_id and e.kind is CareKind.repot and e.voided_at is None
        ]

    def _repotted_since(self, plant_id: PlantId, since: datetime) -> bool:
        """A repot that happened on or after the local day the risk opened (a backdated one never counts)."""
        zone = self.s.zone()
        day = local_date(since, zone)
        return any(local_date(e.happened_at, zone) >= day for e in self._repots(plant_id))

    def _learned_factor(self, plant_id: PlantId) -> float:
        """Section 3 rule 2b: risks opened since the latest repot; capped at 1.0 while outgrown_pot is open."""
        since = max((e.happened_at for e in self._repots(plant_id)), default=None)
        counted = [
            r
            for r in self.risks.values()
            if r.plant_id == plant_id
            and r.close_reason is not RiskCloseReason.dismissed
            and (since is None or r.opened_at > since)
        ]
        fast = sum(r.kind is StandingRiskKind.dries_too_fast for r in counted)
        wet = sum(r.kind is StandingRiskKind.chronically_wet for r in counted)
        a = min(AMOUNT_CLAMP[1], max(AMOUNT_CLAMP[0], AMOUNT_UP**fast * AMOUNT_DOWN**wet))
        if any(r.kind is StandingRiskKind.outgrown_pot for r in self._open_of(plant_id)):
            a = min(a, 1.0)
        return a

    async def _technique_for_en(self, plant_id: PlantId) -> Technique:
        plant = self.s.plant(plant_id)
        learned = 1.0
        profile = await self._profile(plant)
        d = self._diameter(plant)
        estimate = d is None
        diameter = UNKNOWN_POT_CM if d is None else d
        height = plant.pot_height_cm or diameter
        volume = math.pi * diameter**2 * height / 4
        sensitivity = await self._class_of(plant_id)
        factor = WATERING_FACTOR.get(sensitivity.value, 1.0) if sensitivity is not None else 1.0
        suffix = " (estimate)" if estimate else ""
        notes: list[TechniqueNote] = []
        lo: int | None = None
        hi: int | None = None
        medium = plant.medium
        if medium is GrowingMedium.bark:
            method, text = (
                WateringMethod.bark_soak,
                "Soak for 10–15 minutes, then drain, when the roots look light and silvery.",
            )
            estimate = False
        elif medium is GrowingMedium.clay_pebbles_reservoir:
            method, text = (
                WateringMethod.reservoir_refill,
                "Refill the reservoir to a third with dilute nutrients; flush it monthly.",
            )
            estimate = False
        elif medium is GrowingMedium.water_culture:
            method, text = WateringMethod.water_change, "Change or top up the water."
            estimate = False
        elif plant.drainage is Drainage.no:
            method = WateringMethod.measured_small
            learned = min(self._learned_factor(plant_id), 1.0)
            lo = hi = amount_ml(volume, NO_DRAINAGE_FRACTION, factor * learned)
            text = f"About {lo} ml{suffix}, poured slowly in small amounts."
            notes.append(
                TechniqueNote(
                    key="technique.note.no_drainage",
                    text="This pot has no drainage hole: see its standing risk.",
                )
            )
        else:
            learned = self._learned_factor(plant_id)
            lo = amount_ml(volume, AMOUNT_FRACTION[0], factor * learned)
            hi = amount_ml(volume, AMOUNT_FRACTION[1], factor * learned)
            if profile.crown_rot_prone:
                method = WateringMethod.bottom
                text = f"About {lo}–{hi} ml{suffix}, water from below: stand the pot in water for 15 minutes, then drain."
            else:
                method = WateringMethod.soak_and_drain
                text = f"About {lo}–{hi} ml{suffix}, soak and drain."
            if plant.drainage is Drainage.unknown:
                notes.insert(
                    0,
                    TechniqueNote(
                        key="technique.note.drainage_unknown",
                        text=f"If the pot has no drainage hole, give only about {round_half_up(NO_DRAINAGE_FRACTION * factor * min(learned, 1.0) * volume)} ml.",
                    ),
                )
        empty_saucer = bool(plant.saucer) and method in (
            WateringMethod.soak_and_drain,
            WateringMethod.bottom,
            WateringMethod.bark_soak,
        )
        if empty_saucer:
            notes.append(
                TechniqueNote(
                    key="technique.note.saucer", text="Empty the saucer after 15 minutes."
                )
            )
        if profile.water_quality_sensitive:
            notes.append(
                TechniqueNote(
                    key="technique.note.water_quality",
                    text="Use rainwater or filtered water at room temperature.",
                )
            )
        if self._gnats(plant_id):
            notes.append(TechniqueNote(key="technique.note.fungus_gnats", text=GNAT_NOTE))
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
            amount_note=amount_note(learned),
        )

    def _gnats(self, plant_id: PlantId) -> bool:
        proto = self._active_protocol(plant_id, ProtocolKind.pest)
        return proto is not None and proto.pest_type is PestType.fungus_gnats

    async def _check_wording_en(self, plant_id: PlantId) -> CheckWording | None:
        plant = self.s.plant(plant_id)
        note = GNAT_NOTE if self._gnats(plant_id) else None
        return wording_for(
            plant.medium, await self._class_of(plant_id), self._diameter(plant), note
        )

    def _check_wording_for_en(
        self,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        *,
        pot_diameter_cm: float | None = None,
    ) -> CheckWording | None:
        return wording_for(medium, sensitivity, pot_diameter_cm)

    # -- light advice ------------------------------------------------------------------------------

    async def _best_spot_en(self, plant_id: PlantId) -> BestSpotAdvice:
        plant = self.s.plant(plant_id)
        if plant.outdoor:
            reason, text = UnavailableReason.outdoor, "Spot comparison is for indoor plants."
        elif self.s.location is None:
            reason, text = UnavailableReason.no_location, "Light advice is not available yet."
        else:
            reason, text = UnavailableReason.not_computed, "Light advice is not available yet."
        return BestSpotAdvice(
            plant_id=plant_id,
            outcome=BestSpotOutcome.not_available,
            key="spot.not_available",
            text=text,
            current_band=None,
            current_dli=None,
            spots=(),
            scorch_warning=None,
            unavailable_reason=reason,
            is_estimate=True,
        )

    # -- protocol state ----------------------------------------------------------------------------

    async def _active_pest_protocol_en(self, plant_id: PlantId) -> PestProtocolView | None:
        self.s.plant(plant_id)
        p = self._active_protocol(plant_id, ProtocolKind.pest)
        if p is None or p.pest_type is None:
            return None
        name = p.pest_type.value.replace("_", " ").capitalize()
        if p.pest_type is PestType.fungus_gnats:
            text = f"{name}: set traps and let the top 2–3 cm dry before watering."
        elif p.phase is PestPhase.inspections:
            text = f"{name}: treatment done, {p.clean} of 2 clean inspections. Keep it apart from other plants."
        else:
            due = f" due {date_text(p.next_due_on)}" if p.next_due_on else ""
            text = f"{name}: treatment round {p.rounds_done + 1} of {p.rounds_total}{due}. Keep it apart from other plants."
        return PestProtocolView(
            protocol_id=p.id,
            plant_id=plant_id,
            pest_type=p.pest_type,
            started_at=p.started_at,
            phase=p.phase,
            rounds_total=p.rounds_total,
            rounds_done=p.rounds_done,
            next_due_on=p.next_due_on,
            clean_inspections=p.clean,
            key=f"pest.{p.pest_type.value}",
            text=text,
        )

    async def _recovery_episode_en(self, plant_id: PlantId) -> RecoveryEpisode | None:
        self.s.plant(plant_id)
        p = self._active_protocol(plant_id, ProtocolKind.recovery)
        if p is None:
            return None
        started = local_date(p.started_at, self.s.zone())
        return RecoveryEpisode(
            episode_id=p.id,
            plant_id=plant_id,
            started_at=p.started_at,
            started_on=started,
            hold_in_place_until=started + timedelta(days=HOLD_IN_PLACE_DAYS),
            rescue=p.rescue,
            rescue_plan_log_id=None,
            stall_clock_from=p.started_at,
            stall_due_on=started + DEFAULTS.stall_after,
            second_opinion_requested_at=p.second_opinion_at,
        )

    async def _upgrade_suggestion_en(self, plant_id: PlantId) -> UpgradeSuggestion | None:
        plant = self.s.plant(plant_id)
        p = self._active_protocol(plant_id, ProtocolKind.recovery)
        sug = p.suggested if p is not None else None
        if sug is None or sug.from_status is not plant.status or self._withdrawn(plant_id, sug):
            return None
        return sug

    def _worse_answers(self, plant_id: PlantId, since: datetime) -> list[datetime]:
        """When check-ins (follow_up, rescue_checkpoint) of the plant were answered "worse" since then."""
        return [
            o.resolved_at
            for o in self.s.occurrences.values()
            if o.plant_id == plant_id
            and o.kind in (TaskKind.follow_up, TaskKind.rescue_checkpoint)
            and o.state is TaskState.done
            and o.resolved_at is not None
            and o.resolved_at >= since
            and (o.payload or {}).get("observed") == "worse"
        ]

    def _withdrawn(self, plant_id: PlantId, sug: UpgradeSuggestion) -> bool:
        """A symptom observed or recorded, or a check-in answered worse, since the suggestion (rule 6)."""
        return any(
            x.plant_id == plant_id and max(x.observed_at, x.recorded_at) >= sug.suggested_at
            for x in self.s.symptoms.values()
        ) or bool(self._worse_answers(plant_id, sug.suggested_at))

    def run_daily(self) -> None:
        """The upgrade-suggestion part of the care.daily job (care-advisor.md section 6 rule 6)."""
        s = self.s
        now = s.now()
        for p in sorted(self.protocols.values(), key=lambda p: p.id):
            if p.kind is not ProtocolKind.recovery or p.state is not ProtocolState.active:
                continue
            plant = s.plant(p.plant_id)
            if (
                p.suggested is not None
                and p.suggested.from_status is plant.status
                and not self._withdrawn(plant.id, p.suggested)
            ):
                continue
            changes = [
                h
                for h in s.health_log
                if h.plant_id == plant.id and h.kind is HealthLogKind.status_change
            ]
            if (
                not changes
                or now - max(h.happened_at for h in changes) < DEFAULTS.upgrade_clean_period
            ):
                continue
            symptoms = [x.observed_at for x in s.symptoms.values() if x.plant_id == plant.id]
            symptoms += self._worse_answers(plant.id, p.started_at)
            if any(now - at < DEFAULTS.upgrade_clean_period for at in symptoms):
                continue
            since = max([p.started_at, *symptoms])
            signs = [
                (g.happened_at, PositiveSign.growth)
                for g in s.growth.values()
                if g.plant_id == plant.id and g.voided_at is None and g.happened_at > since
            ] + [
                (c.recorded_at, PositiveSign.photo_better)
                for c in s.comparisons.values()
                if c.plant_id == plant.id and c.outcome.value == "better" and c.recorded_at > since
            ]
            if not signs:
                continue
            at, sign = max(signs)
            to = (
                PlantStatus.stressed
                if plant.status is PlantStatus.critical
                else PlantStatus.healthy
            )
            what = "New growth" if sign is PositiveSign.growth else "A better photo"
            p.suggested = UpgradeSuggestion(
                plant_id=plant.id,
                from_status=plant.status,
                to_status=to,
                positive_sign=sign,
                positive_sign_at=at,
                suggested_at=now,
                key=f"upgrade.{to.value}",
                text=f"{what} on {date_text(local_date(at, s.zone()))} and no new symptoms for 14 days: mark it {to.value}?",
            )
            s.emit(
                ev.UpgradeSuggestedEvent, plant_id=plant.id, from_status=plant.status, to_status=to
            )

    async def _current_plan_en(self, plant_id: PlantId) -> PlanView | None:
        self.s.plant(plant_id)
        episode = await self.recovery_episode(plant_id)
        diag = await self.sv.health.open_diagnosis(plant_id)
        if episode is None or diag is None:
            return None
        content = diag.content
        start = local_date(diag.recorded_at, self.s.zone())
        advice = await self.engine.guarded_advice(plant_id)
        risks = {r.kind for r in self._open_of(plant_id)}
        steps: list[PlanStepView] = []
        stages = (
            [(x.day_offset, x.action, x.wording, x.observation) for x in content.staged_plan.stages]
            if content.staged_plan is not None
            else [
                (0, a.action, a.wording, None)
                for a in content.actions
                if a.action is not DiagnosisAction.observe
            ]
            + [
                (
                    d,
                    DiagnosisAction.observe,
                    "Check how it looks.",
                    content.follow_up.observation if content.follow_up else None,
                )
                for d in (7, 14)
            ]
        )
        for offset, action, wording, observation in stages:
            held, reason, shown = False, None, wording
            if (
                action in (DiagnosisAction.water, DiagnosisAction.withhold_water)
                and advice.action.value != "water"
            ):
                held, shown = True, "Check the soil first"
            elif (
                action in (DiagnosisAction.feed, DiagnosisAction.feed_half_strength)
                and advice.feed.value == "held"
            ):
                held, shown = True, "No feeding for now"
            elif action is DiagnosisAction.repot and not (
                content.issue_key in (IssueKey.pests, IssueKey.root_bound)
                or risks
                & {
                    StandingRiskKind.no_drainage,
                    StandingRiskKind.pot_too_large,
                    StandingRiskKind.chronically_wet,
                }
            ):
                held, reason = True, "Repotting adds stress to a struggling plant."
            elif (
                action is DiagnosisAction.move
                and start + timedelta(days=offset) < episode.hold_in_place_until
                and content.issue_key not in (IssueKey.low_light, IssueKey.scorch)
            ):
                held, reason = True, "Keep it in one place for the first two weeks."
            steps.append(
                PlanStepView(
                    day_offset=offset,
                    due_on=start + timedelta(days=offset),
                    action=action,
                    wording=shown,
                    observation=observation,
                    held=held,
                    held_reason=reason,
                    occurrence_id=None,
                )
            )
        return PlanView(
            plant_id=plant_id,
            plan_kind=PlanKind.staged,
            health_log_id=None,
            diagnosis_id=diag.id,
            starts_on=start,
            steps=tuple(steps),
            standing_instructions=content.staged_plan.standing_instructions
            if content.staged_plan
            else None,
        )

    # -- monthly report ----------------------------------------------------------------------------

    @staticmethod
    def _month_bounds(month: str) -> tuple[date, date]:
        try:
            year, mon = (int(x) for x in month.split("-"))
            if len(month) != 7 or not 1 <= mon <= 12:
                raise ValueError(month)
            first = date(year, mon, 1)
        except ValueError:
            raise ValidationFailed("month", "format") from None
        nxt = date(year + (mon == 12), mon % 12 + 1, 1)
        return first, nxt

    def _status_at(self, plant: Plant, at: datetime) -> PlantStatus:
        changes = sorted(
            (
                h
                for h in self.s.health_log
                if h.plant_id == plant.id and h.kind is HealthLogKind.status_change
            ),
            key=lambda h: (h.happened_at, h.id),
        )
        if not changes:
            return plant.status
        status = changes[0].old_status or plant.status
        for h in changes:
            if (
                h.happened_at < at and h.new_status is not None
            ):  # a change at `at` is the next month's
                status = h.new_status
        return status

    async def build_report(self, month: str) -> MonthlyReport:
        first, nxt = self._month_bounds(month)
        s = self.s
        if month in self.reports:
            return self.reports[month]
        if s.today() < nxt:
            raise Refused("month_not_over")
        zone = s.zone()
        start_at = datetime.combine(first, time(0), tzinfo=zone)
        end_at = datetime.combine(nxt, time(0), tzinfo=zone)

        def inside(at: datetime) -> bool:
            return start_at <= at < end_at

        previous = self.reports.get(f"{first - timedelta(days=1):%Y-%m}")
        prev_declining = (
            {r.plant_id for r in previous.plants if r.trend is ReportTrend.declining}
            if previous
            else set()
        )
        plants = []
        for p in sorted(s.plants.values(), key=lambda p: p.id):
            if (p.archived_at is not None and p.archived_at < end_at) or p.added_at >= end_at:
                continue  # archived is judged at the end of the month (section 8 rule 1)
            a, b = self._status_at(p, start_at), self._status_at(p, end_at)
            symptom = any(x.plant_id == p.id and inside(x.observed_at) for x in s.symptoms.values())
            sign = any(
                g.plant_id == p.id and g.voided_at is None and inside(g.happened_at)
                for g in s.growth.values()
            ) or any(
                c.plant_id == p.id and c.outcome.value == "better" and inside(c.recorded_at)
                for c in s.comparisons.values()
            )
            if b < a:
                trend = ReportTrend.recovering
            elif b > a:
                trend = ReportTrend.declining
            elif sign and not symptom:
                trend = ReportTrend.recovering
            elif symptom and not sign:
                trend = ReportTrend.declining
            else:
                trend = ReportTrend.stable
            plants.append(
                ReportPlant(
                    plant_id=p.id,
                    name=p.nickname,
                    trend=trend,
                    status_start=a,
                    status_end=b,
                    declining_two_months=trend is ReportTrend.declining and p.id in prev_declining,
                )
            )
        changes = tuple(
            ReportStatusChange(
                plant_id=h.plant_id,
                old_status=h.old_status,
                new_status=h.new_status,
                happened_at=h.happened_at,
            )
            for h in sorted(s.health_log, key=lambda h: (h.happened_at, h.id))
            if h.kind is HealthLogKind.status_change
            and h.old_status
            and h.new_status
            and inside(h.happened_at)
        )
        risks = sorted(self.risks.values(), key=lambda r: r.risk_id)
        opened = tuple(
            ReportRisk(risk_id=r.risk_id, plant_id=r.plant_id, kind=r.kind, at=r.opened_at)
            for r in risks
            if inside(r.opened_at)
        )
        closed = tuple(
            ReportRisk(
                risk_id=r.risk_id,
                plant_id=r.plant_id,
                kind=r.kind,
                at=r.closed_at,
                close_reason=r.close_reason,
            )
            for r in risks
            if r.closed_at is not None and inside(r.closed_at)
        )
        last = nxt - timedelta(days=1)
        on_time = late = skipped = 0
        for o in await self.sv.tasks.resolved_between(first, last):
            if o.state is TaskState.done and o.resolved_at is not None:
                if local_date(o.resolved_at, zone) <= o.original_latest_on:
                    on_time += 1
                else:
                    late += 1
        for o in await self.sv.tasks.with_latest_between(first, last):
            by_system = o.state is TaskState.superseded or (
                o.state is TaskState.cancelled and o.cancelled_by is None
            )
            if o.state is not TaskState.done and not by_system:
                skipped += 1
        counts = {t: sum(1 for r in plants if r.trend is t) for t in ReportTrend}
        headline = (
            f"{first:%B}: {counts[ReportTrend.recovering]} recovering, "
            f"{counts[ReportTrend.stable]} stable, {counts[ReportTrend.declining]} declining."
        )
        report = MonthlyReport(
            month=month,
            built_at=s.now(),
            plants=tuple(plants),
            status_changes=changes,
            risks_opened=opened,
            risks_closed=closed,
            done_on_time=on_time,
            done_late=late,
            skipped=skipped,
            headline=headline,
        )
        self.reports[month] = report
        s.emit(ev.HealthReportBuiltEvent, month=month)
        return report

    async def _latest_report_en(self) -> MonthlyReport | None:
        return self.reports[max(self.reports)] if self.reports else None

    async def _report_ready_en(self) -> ReportNotice | None:
        latest = await self.latest_report()
        if latest is None or latest.month in self.announced:
            return None
        return ReportNotice(
            month=latest.month, line="Your monthly plant report is ready — open it from Home."
        )

    # -- languages: the public text methods (tests/fakes/lang.py marks a non-English reader) -------

    async def standing_risks(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> tuple[StandingRisk, ...]:
        return mark(lang, await self._standing_risks_en(plant_id))

    async def open_risks(self, *, lang: Language = Language.en) -> tuple[StandingRisk, ...]:
        return mark(lang, await self._open_risks_en())

    async def room_patterns(
        self, room_id: RoomId | None = None, *, lang: Language = Language.en
    ) -> tuple[RoomPattern, ...]:
        return mark(lang, await self._room_patterns_en(room_id))

    async def technique_for(self, plant_id: PlantId, *, lang: Language = Language.en) -> Technique:
        return mark(lang, await self._technique_for_en(plant_id))

    async def check_wording(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> CheckWording | None:
        return mark(lang, await self._check_wording_en(plant_id))

    async def best_spot(self, plant_id: PlantId, *, lang: Language = Language.en) -> BestSpotAdvice:
        return mark(lang, await self._best_spot_en(plant_id))

    async def active_pest_protocol(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PestProtocolView | None:
        return mark(lang, await self._active_pest_protocol_en(plant_id))

    async def recovery_episode(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> RecoveryEpisode | None:
        return mark(lang, await self._recovery_episode_en(plant_id))

    async def upgrade_suggestion(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> UpgradeSuggestion | None:
        return mark(lang, await self._upgrade_suggestion_en(plant_id))

    async def current_plan(
        self, plant_id: PlantId, *, lang: Language = Language.en
    ) -> PlanView | None:
        return mark(lang, await self._current_plan_en(plant_id))

    async def latest_report(self, *, lang: Language = Language.en) -> MonthlyReport | None:
        return mark(lang, await self._latest_report_en())

    async def report_ready(self, *, lang: Language = Language.en) -> ReportNotice | None:
        return mark(lang, await self._report_ready_en())

    def check_wording_for(
        self,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        *,
        pot_diameter_cm: float | None = None,
        lang: Language = Language.en,
    ) -> CheckWording | None:
        return mark(
            lang, self._check_wording_for_en(medium, sensitivity, pot_diameter_cm=pot_diameter_cm)
        )

    async def mark_announced(self, month: str) -> None:
        if month not in self.reports:
            raise NotFound("report", month)
        self.announced.add(month)

    async def report_unseen(self, member_id: MemberId) -> bool:
        self.s.member(member_id)
        latest = await self.latest_report()
        return latest is not None and (latest.month, member_id) not in self.seen

    async def mark_seen(self, member_id: MemberId) -> None:
        self.s.member(member_id)
        latest = await self.latest_report()
        if latest is not None:
            self.seen.add((latest.month, member_id))

    # -- the subscribers ---------------------------------------------------------------------------

    async def settle(self) -> None:
        """Deliver every event written since the last call to the advisor's subscribers."""
        s = self.s
        while self._cursor < len(s.events):
            event = s.events[self._cursor]
            self._cursor += 1
            plant_id: PlantId | None = getattr(event, "plant_id", None)
            if isinstance(event, ev.PlantArchivedEvent):
                await self._archived(event.plant_id)
            elif isinstance(event, ev.PlantPurgedEvent):
                self._purged(event.plant_id)
            elif (
                plant_id is None
                or plant_id not in s.plants
                or s.plants[plant_id].archived_at is not None
            ):
                continue
            elif isinstance(event, ev.DiagnosisRecordedEvent):
                await self._diagnosed(event)
            elif isinstance(event, ev.StatusChangedEvent):
                self._status_changed(event)
            elif isinstance(
                event,
                ev.PlantCreatedEvent
                | ev.PlantFactsChangedEvent
                | ev.SpeciesSetEvent
                | ev.PlacementChangedEvent
                | ev.PlantRestoredEvent
                | ev.CareLoggedEvent,
            ):
                await self.evaluate_risks(plant_id)
            elif isinstance(event, ev.OccurrenceResolvedEvent):
                await self._resolved(event)

    def _purged(self, plant_id: PlantId) -> None:
        """Like the real on_purged: the plant's dismissal holds go with it."""
        self.holds = {h for h in self.holds if h[0] != plant_id}
        self.repot_holds.pop(plant_id, None)
        self.diagnosis_holds = {h: d for h, d in self.diagnosis_holds.items() if h[0] != plant_id}

    async def _archived(self, plant_id: PlantId) -> None:
        for risk in self._open_of(plant_id):
            await self._close(risk, RiskCloseReason.condition_gone)
        for p in sorted(self.protocols.values(), key=lambda p: p.id):
            if p.plant_id == plant_id and p.state is ProtocolState.active:
                self._end_protocol(p, ProtocolState.cancelled)

    async def _diagnosed(self, event: ev.DiagnosisRecordedEvent) -> None:
        plant = self.s.placed(event.plant_id)
        for kind in event.risks_noticed:
            if (
                kind is StandingRiskKind.outgrown_pot
                or (plant.id, kind) in self.holds
                or self._diagnosis_held(plant.id, kind)
            ):
                continue  # measured only; a hold keeps it closed (QA round 2026-12-13)
            if not any(r.kind is kind for r in self._open_of(plant.id)):
                await self._open(
                    plant,
                    kind,
                    (TriggerFact(name="diagnosis_id", value=str(event.diagnosis_id)),),
                    event.diagnosis_id,
                )
        await self.evaluate_risks(plant.id)
        if (
            event.pest_type is not None
            and self._active_protocol(plant.id, ProtocolKind.pest) is None
        ):
            await self._start_pest(plant, event.pest_type)

    async def _start_pest(self, plant: Plant, pest: PestType) -> None:
        rounds, _ = PEST_SERIES[pest]
        today = self.s.today()
        proto = self._start_protocol(
            plant.id,
            ProtocolKind.pest,
            pest_type=pest,
            rounds_total=rounds,
            phase=PestPhase.traps if pest is PestType.fungus_gnats else PestPhase.rounds,
            next_due_on=today,
        )
        base = f"care:pest:{proto.id}:{proto.series}"
        src = f"protocol:{proto.id}"
        await self._create(
            TaskKind.isolate, TaskOrigin.pest_protocol, plant.id, today, f"{base}:isolate", src, {}
        )
        if pest is PestType.fungus_gnats:
            proto.rounds[1] = await self._create(
                TaskKind.set_traps,
                TaskOrigin.pest_protocol,
                plant.id,
                today,
                f"{base}:traps",
                src,
                {},
            )
        else:
            proto.rounds[1] = await self._create(
                TaskKind.pest_treatment,
                TaskOrigin.pest_protocol,
                plant.id,
                today,
                f"{base}:round:1",
                src,
                {},
            )
        for other in await self.sv.inventory.neighbours(plant.id, 1.0):
            await self._create(
                TaskKind.pest_inspection,
                TaskOrigin.pest_protocol,
                other,
                today,
                f"{base}:neighbour:{other}",
                src,
                {"source_plant_id": plant.id},
            )

    def _status_changed(self, event: ev.StatusChangedEvent) -> None:
        episode = self._active_protocol(event.plant_id, ProtocolKind.recovery)
        if event.new_status is PlantStatus.healthy:
            if episode is not None:
                self._end_protocol(episode, ProtocolState.completed)
            return
        if episode is None:
            episode = self._start_protocol(event.plant_id, ProtocolKind.recovery)
        episode.suggested = None
        if event.new_status is PlantStatus.critical and episode.rescue is RescueState.not_requested:
            episode.rescue = RescueState.requested

    async def _resolved(self, event: ev.OccurrenceResolvedEvent) -> None:
        if event.state is not TaskState.done:
            return
        for p in sorted(self.protocols.values(), key=lambda p: p.id):
            if (
                p.plant_id != event.plant_id
                or p.state is not ProtocolState.active
                or p.kind is not ProtocolKind.pest
            ):
                continue
            n = next((k for k, oid in p.rounds.items() if oid == event.occurrence_id), None)
            if n is None or p.pest_type is None:
                continue
            if n > 100:  # a clean inspection
                if event.response is TaskResponse.nothing_found:
                    p.clean += 1
                    if p.clean == 2:
                        self._end_protocol(p, ProtocolState.completed)
                return
            done_on = local_date(
                self.s.occurrence(event.occurrence_id).resolved_at or self.s.now(), self.s.zone()
            )
            base = f"care:pest:{p.id}:{p.series}"
            src = f"protocol:{p.id}"
            if p.pest_type is not PestType.fungus_gnats:
                p.rounds_done = n
            if p.rounds_done < p.rounds_total:
                gap = PEST_SERIES[p.pest_type][1]
                p.next_due_on = done_on + timedelta(days=gap)
                p.rounds[n + 1] = await self._create(
                    TaskKind.pest_treatment,
                    TaskOrigin.pest_protocol,
                    p.plant_id,
                    p.next_due_on,
                    f"{base}:round:{n + 1}",
                    src,
                    {},
                )
            else:
                p.phase, p.next_due_on = PestPhase.inspections, done_on + timedelta(days=7)
                for k, days in ((1, 7), (2, 21)):
                    oid = await self._create(
                        TaskKind.pest_inspection,
                        TaskOrigin.pest_protocol,
                        p.plant_id,
                        done_on + timedelta(days=days),
                        f"{base}:clean:{k}",
                        src,
                        {},
                    )
                    p.rounds[100 + k] = oid
            return


class FakeCareAdvisorArrange:
    """CareAdvisorArrange: plants and facts through FakeInventory and FakeHealth, then settle()."""

    def __init__(
        self,
        services: FakeServices,
        engine: FakeEngine,
        profiles: ProfileBook,
        advisor: FakeCareAdvisor,
        clock: ManualClock,
    ) -> None:
        self.sv = services
        self.engine = engine
        self.profiles = profiles
        self.advisor = advisor
        self.clock = clock
        self._base = FakeEngineArrange(services, engine)
        self._n = 0
        self._helper_n = 0

    async def plant(
        self,
        *,
        medium: GrowingMedium = GrowingMedium.soil,
        sensitivity: WateringSensitivity | None = WateringSensitivity.average,
        pot_size: PotSize = PotSize.medium,
        pot_diameter_cm: float | None = None,
        pot_height_cm: float | None = None,
        drainage: Drainage = Drainage.yes,
        saucer: bool | None = None,
        canopy_width_m: float | None = None,
        crown_rot_prone: bool = False,
        water_quality_sensitive: bool = False,
        species_known: bool = True,
        new_to_home_on: date | None = None,
        status: PlantStatus = PlantStatus.healthy,
        outdoor: bool = False,
    ) -> PlantId:
        self._n += 1
        admin = await self._base.admin()
        key = SpeciesKey(f"arranged species {self._n}") if species_known else None
        plant = await self.sv.inventory.create_plant(
            admin,
            NewPlant(
                room_id=await self._base.room(outdoor),
                species_key=key,
                species_name=f"Arranged {self._n}" if species_known else None,
                medium=medium,
                pot_size=pot_size,
                drainage=drainage,
                new_to_home_on=new_to_home_on,
            ),
        )
        if key is not None:
            self.profiles.put(
                GENERIC_PROFILE.model_copy(
                    update={
                        "species_key": key,
                        "crown_rot_prone": crown_rot_prone,
                        "water_quality_sensitive": water_quality_sensitive,
                        "watering_sensitivity": sensitivity or WateringSensitivity.average,
                    }
                )
            )
        self.engine.sensitivity_override[plant.id] = sensitivity
        facts: dict[str, Any] = {}
        if pot_diameter_cm is not None:
            facts["pot_diameter_cm"] = pot_diameter_cm
        if pot_height_cm is not None:
            facts["pot_height_cm"] = pot_height_cm
        if saucer is not None:
            facts["saucer"] = saucer
        if facts:
            await self.sv.inventory.update_facts(admin, plant.id, PlantFactsUpdate(**facts))
        if canopy_width_m is not None:
            await self.sv.inventory.set_height(
                admin, plant.id, HeightPreset.table, canopy_width_m=canopy_width_m
            )
        if status is not PlantStatus.healthy:
            await self.set_status(plant.id, status)
        return plant.id

    async def update_facts(self, plant_id: PlantId, **facts: object) -> None:
        admin = await self._base.admin()
        if "species_key" in facts:
            key = facts.pop("species_key")
            assert key is None or isinstance(key, str)
            await self.sv.inventory.set_species(
                admin, plant_id, SpeciesKey(key) if key else None, str(key) if key else None, None
            )
        if facts:
            await self.sv.inventory.update_facts(admin, plant_id, PlantFactsUpdate(**facts))

    async def set_status(self, plant_id: PlantId, status: PlantStatus) -> None:
        admin = await self._base.admin()
        await self.sv.health.set_status(
            admin, plant_id, status, reason="arranged", source=StatusSource.admin
        )

    async def diagnose(
        self,
        plant_id: PlantId,
        *,
        issue_key: IssueKey,
        pest_type: PestType | None = None,
        risks_noticed: tuple[StandingRiskKind, ...] = (),
    ) -> DiagnosisId:
        content = DiagnosisContent(
            summary="Arranged diagnosis.",
            causes=(DiagnosisCause(issue=issue_key, label=issue_key.value, evidence="arranged"),),
            actions=(),
            do_not=(),
            issue_key=issue_key,
            pest_type=pest_type,
            risks_noticed=risks_noticed,
            suggested_status=None,
            follow_up=None,
            staged_plan=None,
        )
        return (
            await self.sv.health.record_diagnosis(SYSTEM, plant_id, content, analysis_id=None)
        ).id

    async def member(self, role: Role) -> Actor:
        admin = await self._base.admin()
        if role is Role.admin:
            return admin
        invite = await self.sv.users.create_invite(admin)
        self._helper_n += 1
        m = await self.sv.users.redeem_invite(
            invite.code, 300000 + self._helper_n, f"Helper {self._helper_n}"
        )
        return member_actor(m.id, m.role)

    async def archive(self, plant_id: PlantId) -> None:
        await self.sv.inventory.archive(await self._base.admin(), plant_id)

    async def undo_repot(self, plant_id: PlantId) -> None:
        admin = await self._base.admin()
        latest = next(e for e in await self.sv.care.entries(plant_id) if e.kind is CareKind.repot)
        await self.sv.care.void(admin, UndoTarget(kind="care", id=latest.id))
        await self.advisor.settle()

    async def repot(self, plant_id: PlantId, *, happened_at: datetime | None = None) -> None:
        await self.sv.care.log_care(
            await self._base.admin(),
            plant_id,
            CareInput(kind=CareKind.repot, happened_at=happened_at),
        )
        await self.advisor.settle()

    async def settle(self) -> None:
        await self.advisor.settle()

    async def record_symptom(
        self, plant_id: PlantId, *, observed_at: datetime | None = None
    ) -> None:
        await self.sv.health.record_symptom(
            await self._base.admin(), plant_id, SymptomKind.drooping, observed_at=observed_at
        )

    async def record_growth(self, plant_id: PlantId) -> None:
        await self.sv.health.record_growth(await self._base.admin(), plant_id)

    async def answer_worse(self, plant_id: PlantId) -> None:
        """A rescue checkpoint made due today and answered "worse" now."""
        admin = await self._base.admin()
        now = self.clock.now()
        window = await self.advisor._window(
            TaskKind.rescue_checkpoint,
            TaskOrigin.rescue_checkpoint,
            plant_id,
            self.sv.store.today(),
        )
        made = await self.sv.tasks.create(
            SYSTEM,
            window.model_copy(
                update={
                    "idempotency_key": f"arranged:checkin:{plant_id}:{now.isoformat()}",
                    "observation": ObservationKind.better,
                }
            ),
        )
        await self.sv.tasks.complete(
            admin,
            made.id,
            0,
            CompletionInput(response=TaskResponse.observed, observation=ObservationKind.worse),
            operation_id=f"arranged-worse-{made.id}",
        )

    async def run_daily(self) -> None:
        await self.advisor.settle()
        self.advisor.run_daily()

    def set_today(self, local_date: date) -> None:
        zone = self.sv.store.zone()
        self.clock.set(datetime.combine(local_date, time(9, 0), tzinfo=zone))
