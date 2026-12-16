"""A rules guard for the tests: CareGuard and the slice of Engine that services call.

It reads the real Care, Tasks and Inventory (committed data only, as the real engine does) and
applies care-rules.md sections 4 and 9.4 as far as the services tests need them: the seven cases,
the 12-hour and 24-hour windows, calibration, and the snooze limit by watering class. Tests can
script one occurrence's completion check with `checks`.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from plantnurse.clock import ManualClock, local_date
from plantnurse.config import DEFAULTS
from plantnurse.domain.enums import (
    DecisionAction,
    EvidenceKind,
    FeedAdvice,
    Language,
    PlantStatus,
    ReadingMeaning,
    TaskKind,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    CompletionCheck,
    Evidence,
    Fine,
    Reading,
    ServicesBundle,
)
from tests.fakes.household import CANONICAL_HOUSEHOLD
from tests.fakes.lang import mark

NO_SNOOZE = (
    TaskKind.follow_up,
    TaskKind.rescue_checkpoint,
    TaskKind.isolate,
    TaskKind.pest_treatment,
    TaskKind.pest_inspection,
    TaskKind.set_traps,
    TaskKind.check,
    TaskKind.reservoir_check,
    TaskKind.photo_request,
    TaskKind.intake_question,
)


class RulesGuard:
    def __init__(self, bundle: ServicesBundle, clock: ManualClock) -> None:
        self.bundle = bundle
        self.clock = clock
        self.classes: dict[PlantId, WateringSensitivity | None] = {}
        self.checks: dict[OccurrenceId, CompletionCheck] = {}  # scripted answers
        self.langs: list[Language] = []  # the language each can_complete call was asked in
        self.feed = FeedAdvice.full

    def know(self, ids: Mapping[str, int]) -> None:
        """Learn each canonical plant's watering class from its household data."""
        for p in CANONICAL_HOUSEHOLD.plants:
            self.classes[PlantId(ids[p.key])] = p.sensitivity

    # -- CareGuard ---------------------------------------------------------------------------------

    async def _verdict(
        self, plant_id: PlantId, extra: Reading | None
    ) -> tuple[bool, Reading | None]:
        """(water allowed, the reading that stands in the way, if one does)."""
        now = self.clock.now()
        plant = await self.bundle.inventory.plant(plant_id)
        cycle = await self.bundle.care.care_cycle(plant_id)
        start = cycle.started_by
        readings = list(cycle.readings)
        if (
            extra is not None
            and extra.id not in {r.id for r in readings}
            and (
                start is None
                or (extra.happened_at > start.happened_at and extra.recorded_at > start.recorded_at)
            )
        ):
            readings.append(extra)
        readings.sort(key=lambda r: (r.happened_at, r.id))
        current = readings[-1] if readings else None
        for r in readings:  # a veto in the last 24 hours blocks every plant
            if r.meaning is ReadingMeaning.veto and now - r.happened_at <= DEFAULTS.veto_window:
                return False, r
        if start is not None and now - start.happened_at < DEFAULTS.no_water_after_watering:
            return False, current
        completed = max(0, len(await self.bundle.care.cycles(plant_id)) - 1)
        if (
            plant.status is not PlantStatus.healthy
            or start is None
            or completed < DEFAULTS.calibration_cycles
        ):  # these plants need a fresh ready reading
            fresh = (
                current is not None
                and current.meaning is ReadingMeaning.ready
                and now - current.happened_at <= DEFAULTS.ready_reading_fresh
            )
            return fresh, current
        for r in readings:  # a healthy plant past calibration: any recent not-ready blocks
            if (
                r.meaning is ReadingMeaning.not_ready
                and now - r.happened_at <= DEFAULTS.veto_window
            ):
                return False, r
        return True, None

    async def water_allowed(
        self, plant_id: PlantId, *, with_reading: Reading | None = None
    ) -> bool:
        return (await self._verdict(plant_id, with_reading))[0]

    async def can_complete(
        self, occurrence_id: OccurrenceId, seen_care_revision: int, *, lang: Language = Language.en
    ) -> CompletionCheck:
        self.langs.append(lang)
        if occurrence_id in self.checks:
            return mark(lang, self.checks[occurrence_id])
        occ = await self.bundle.tasks.get(occurrence_id)
        if occ.state not in (TaskState.open, TaskState.snoozed):
            assert occ.resolved_at is not None and occ.resolved_via is not None
            return AlreadyResolved(
                by=occ.resolved_by, at=occ.resolved_at, via=occ.resolved_via, state=occ.state
            )
        plant = await self.bundle.inventory.plant(occ.plant_id)
        if occ.kind in (TaskKind.water, TaskKind.refill) and (
            plant.care_state_revision != seen_care_revision
        ):
            allowed, blocker = await self._verdict(occ.plant_id, None)
            if not allowed:
                evidence = (
                    Evidence(
                        kind=EvidenceKind.reading,
                        summary=f"Soil reported {blocker.level.value}",
                        happened_at=blocker.happened_at,
                        member_id=blocker.member_id,
                        is_estimate=False,
                        record_ref=f"reading:{blocker.id}",
                    )
                    if blocker is not None
                    else Evidence(
                        kind=EvidenceKind.guard,
                        summary="No reading yet",
                        happened_at=None,
                        member_id=None,
                        is_estimate=False,
                        record_ref=None,
                    ),
                )
                return mark(
                    lang,
                    AdviceChanged(current_action=DecisionAction.check_first, evidence=evidence),
                )
        return Fine()

    # -- the slice of Engine services use ----------------------------------------------------------

    async def snooze_limit(self, occurrence_id: OccurrenceId) -> object:
        occ = await self.bundle.tasks.get(occurrence_id)
        plant = await self.bundle.inventory.plant(occ.plant_id)
        if occ.kind in NO_SNOOZE or plant.status is not PlantStatus.healthy:
            return None
        sens = self.classes.get(occ.plant_id) or WateringSensitivity.average
        limit = occ.original_latest_on + timedelta(days=DEFAULTS.snooze_allowance_days[sens.value])
        zone = ZoneInfo(await self.bundle.household.time_zone())
        tomorrow = local_date(self.clock.now(), zone) + timedelta(days=1)
        return limit if tomorrow <= limit else None

    async def guarded_advice(self, plant_id: PlantId) -> object:
        return SimpleNamespace(feed=self.feed)
