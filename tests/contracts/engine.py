"""Conformance suites of the engine protocols (engine.md section 6, T03).

EngineGuardsConformance    guarded_advice (the seven cases, the guard table, readings by medium and
                           class), can_complete, next_check_in_days, estimate, cycle_estimates
EngineWindowsConformance   window_for (every row of care-rules.md section 6), snooze_limit, upcoming,
                           attention
CareGuardConformance       water_allowed, can_complete
DecisionStoreConformance   the currency rule, history, coverage
JobRunnerConformance       run keys, catch-up, both clock-change cases, after, isolation, next_due

A subject's arrange provides the hooks below. The three of engine.md section 6 come first;
CompletionArrange adds the two hooks that can_complete, snooze_limit, upcoming and attention need to
have open or resolved occurrences (listed as a request in the T03 report).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Protocol, cast
from zoneinfo import ZoneInfo

import pytest

from plantnurse.container import (
    Daily,
    EveryTick,
    Interval,
    JobFn,
    JobOutcome,
    JobRunner,
    Monthly,
    Schedule,
    SettingRef,
    WakeFn,
    Weekly,
)
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.engine import CareGuard, Decision, DecisionStore, Engine
from plantnurse.domain.enums import (
    CareOrigin,
    CheckKind,
    ChoreCadence,
    DecisionAction,
    DecisionSource,
    EstimateFlag,
    FeedAdvice,
    GrowingMedium,
    PlantStatus,
    ReadingLevel,
    ReadingMeaning,
    TaskKind,
    TaskOrigin,
    WateringSensitivity,
)
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import (
    CareEntryId,
    DecisionId,
    MemberId,
    OccurrenceId,
    PlantId,
    ReadingId,
)
from plantnurse.domain.services import (
    AdviceChanged,
    AlreadyResolved,
    Fine,
    Occurrence,
)
from tests.contracts.subject import Subject
from tests.fakes import factories

AVG = WateringSensitivity.average
DRY = WateringSensitivity.drought_tolerant
WET = WateringSensitivity.moisture_loving
SOIL = GrowingMedium.soil
BERLIN = ZoneInfo("Europe/Berlin")
HOUR = timedelta(hours=1)
MIN = timedelta(minutes=1)


class EngineArrange(Protocol):
    async def plant(
        self,
        *,
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        status: PlantStatus,
        outdoor: bool = False,
    ) -> PlantId: ...
    async def reading(
        self,
        plant_id: PlantId,
        check_kind: CheckKind,
        level: ReadingLevel,
        *,
        happened_at: datetime,
        recorded_at: datetime,
    ) -> ReadingId: ...
    async def watering(
        self,
        plant_id: PlantId,
        *,
        happened_at: datetime,
        recorded_at: datetime,
        origin: CareOrigin = CareOrigin.app,
    ) -> CareEntryId: ...


class CompletionArrange(EngineArrange, Protocol):
    async def occurrence(
        self,
        plant_id: PlantId,
        kind: TaskKind,
        due_on: date,
        *,
        origin: TaskOrigin = TaskOrigin.decision,
    ) -> OccurrenceId:
        """An open occurrence of that kind, due that day, with the window the engine gives it."""
        ...

    async def resolve(self, occurrence_id: OccurrenceId) -> MemberId:
        """Complete the occurrence as a member; return who."""
        ...

    async def snooze(self, occurrence_id: OccurrenceId, until: date) -> None:
        """Snooze the occurrence until that day, as a member (the real Tasks service)."""
        ...

    async def open_of(self, plant_id: PlantId, kind: TaskKind) -> tuple[Occurrence, ...]:
        """The plant's open or snoozed occurrences of that kind by due day (after whatever follows a
        resolve, such as the next chore, has happened)."""
        ...

    async def admin(self) -> Actor:
        """A member who may log care."""
        ...


class JobRunnerArrange(Protocol):
    def add(
        self,
        name: str,
        schedule: Schedule,
        after: Sequence[str],
        fn: JobFn,
        *,
        wake: WakeFn | None = None,
    ) -> None: ...
    async def set_setting(self, name: str, value: time) -> None: ...
    async def set_time_zone(self, tz: str) -> None: ...


class DecisionStoreArrange(Protocol):
    async def store(self, decision: Decision) -> DecisionId: ...


class DecisionArrange(DecisionStoreArrange, EngineArrange, Protocol):
    """The decision suite also needs plants and a change to a plant's facts."""


def local(day: date, hour: int, minute: int = 0) -> datetime:
    """A household-local (Europe/Berlin) wall time as an aware UTC instant."""
    return datetime.combine(day, time(hour, minute), tzinfo=BERLIN).astimezone(UTC)


def today_of(subject: Subject[Any]) -> date:
    return subject.clock.now().astimezone(BERLIN).date()


READY_LEVEL = {
    CheckKind.top_2cm: ReadingLevel.dry,
    CheckKind.finger_depth: ReadingLevel.dry,
    CheckKind.whole_pot: ReadingLevel.dry_through,
    CheckKind.bark_weight: ReadingLevel.light_silvery,
    CheckKind.reservoir: ReadingLevel.empty,
}
NOT_READY_LEVEL = {
    CheckKind.top_2cm: ReadingLevel.still_moist,
    CheckKind.finger_depth: ReadingLevel.moist,
    CheckKind.whole_pot: ReadingLevel.moist_below,
    CheckKind.bark_weight: ReadingLevel.heavy_or_green,
}
WET_LEVEL: dict[CheckKind, ReadingLevel] = {
    CheckKind.top_2cm: ReadingLevel.wet,
    CheckKind.finger_depth: ReadingLevel.wet,
    CheckKind.whole_pot: ReadingLevel.wet,
    CheckKind.bark_weight: ReadingLevel.wet,
    CheckKind.reservoir: ReadingLevel.fine,
}
CHECK_FOR = {
    (SOIL, WET): CheckKind.top_2cm,
    (SOIL, AVG): CheckKind.finger_depth,
    (SOIL, DRY): CheckKind.whole_pot,
    (SOIL, None): CheckKind.finger_depth,
    (GrowingMedium.bark, AVG): CheckKind.bark_weight,
    (GrowingMedium.clay_pebbles_reservoir, AVG): CheckKind.reservoir,
}


class EngineGuardsConformance:
    """Engine.guarded_advice, can_complete, next_check_in_days, estimate, cycle_estimates."""

    async def _critical(self, subject: Subject[Engine]) -> PlantId:
        arrange = cast(EngineArrange, subject.arrange)
        return await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.critical)

    async def _allowed(self, subject: Subject[Engine], plant_id: PlantId) -> bool:
        return (await subject.impl.guarded_advice(plant_id)).action is DecisionAction.water

    async def _past_calibration(
        self,
        subject: Subject[Engine],
        *,
        sensitivity: WateringSensitivity | None = AVG,
        medium: GrowingMedium = SOIL,
        last_hours_ago: float = 6 * 24,
    ) -> PlantId:
        """A healthy plant with four waterings (three completed cycles); the last one that long ago."""
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(
            medium=medium, sensitivity=sensitivity, status=PlantStatus.healthy
        )
        now = subject.clock.now()
        for back in (30, 22, 14):
            at = now - timedelta(days=back)
            await arrange.watering(pid, happened_at=at, recorded_at=at)
        last = now - timedelta(hours=last_hours_ago)
        await arrange.watering(pid, happened_at=last, recorded_at=last)
        return pid

    # -- the seven cases of care-rules.md section 4 -----------------------------------------------

    async def test_case_1_ready_reading_allows_water(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._critical(subject)
        at = subject.clock.now() - 30 * MIN
        await arrange.reading(
            pid, CheckKind.finger_depth, ReadingLevel.dry, happened_at=at, recorded_at=at
        )
        advice = await subject.impl.guarded_advice(pid)
        assert advice.action is DecisionAction.water
        assert any(e.record_ref and e.record_ref.startswith("reading:") for e in advice.evidence)

    async def test_case_2_ready_then_watered_is_check_first(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._critical(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        await arrange.watering(pid, happened_at=now - 20 * MIN, recorded_at=now - 20 * MIN)
        advice = await subject.impl.guarded_advice(pid)
        assert advice.action is not DecisionAction.water
        assert advice.action is DecisionAction.skip or advice.action is DecisionAction.check_first

    async def test_case_3_ready_then_not_ready(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._critical(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.moist,
            happened_at=now - 20 * MIN,
            recorded_at=now - 20 * MIN,
        )
        assert not await self._allowed(subject, pid)

    async def test_case_4_ready_then_wet(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._critical(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.wet,
            happened_at=now - 20 * MIN,
            recorded_at=now - 20 * MIN,
        )
        assert not await self._allowed(subject, pid)

    async def test_case_5_wet_then_ready_is_still_vetoed(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._critical(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.wet,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 20 * MIN,
            recorded_at=now - 20 * MIN,
        )
        assert not await self._allowed(subject, pid)

    async def test_case_6_no_reading_is_check_first(self, subject: Subject[Engine]) -> None:
        pid = await self._critical(subject)
        advice = await subject.impl.guarded_advice(pid)
        assert advice.action is DecisionAction.check_first
        assert advice.check_kind is CheckKind.finger_depth

    async def test_case_7_reading_before_a_late_entry_does_not_belong_to_the_cycle(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._critical(subject)
        base = subject.clock.now()  # 06:00 local
        subject.clock.set(base + 15 * HOUR + MIN)  # 21:01
        reading_at = base + 6 * HOUR + 30 * MIN  # 12:30 happened and recorded
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=reading_at,
            recorded_at=reading_at,
        )
        # entered at 21:00, dated 08:00: the reading happened after it but was recorded before it
        await arrange.watering(pid, happened_at=base + 2 * HOUR, recorded_at=base + 15 * HOUR)
        advice = await subject.impl.guarded_advice(pid)
        assert advice.action is not DecisionAction.water

    # -- the guard table -------------------------------------------------------------------------

    async def test_stale_ready_reading_is_not_enough_for_a_plant_in_trouble(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        for status in (PlantStatus.stressed, PlantStatus.critical):
            pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=status)
            at = subject.clock.now() - 25 * HOUR
            await arrange.reading(
                pid, CheckKind.finger_depth, ReadingLevel.dry, happened_at=at, recorded_at=at
            )
            assert (await subject.impl.guarded_advice(pid)).action is DecisionAction.check_first

    async def test_new_and_calibrating_plants_need_a_fresh_ready_reading(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        now = subject.clock.now()
        new = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.healthy)
        assert (await subject.impl.guarded_advice(new)).action is DecisionAction.check_first
        await arrange.reading(
            new,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 2 * HOUR,
            recorded_at=now - 2 * HOUR,
        )
        assert await self._allowed(subject, new)
        calibrating = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.healthy)
        for back in (20, 10):
            at = now - timedelta(days=back)
            await arrange.watering(calibrating, happened_at=at, recorded_at=at)
        assert (await subject.impl.guarded_advice(calibrating)).action is DecisionAction.check_first

    async def test_healthy_plant_past_calibration_needs_no_reading(
        self, subject: Subject[Engine]
    ) -> None:
        pid = await self._past_calibration(subject)
        assert await self._allowed(subject, pid)

    async def test_not_ready_reading_in_last_day_blocks_a_healthy_plant(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._past_calibration(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.moist,
            happened_at=now - 3 * HOUR,
            recorded_at=now - 3 * HOUR,
        )
        assert not await self._allowed(subject, pid)
        later = await self._past_calibration(subject)
        await arrange.reading(
            later,
            CheckKind.finger_depth,
            ReadingLevel.moist,
            happened_at=now - 30 * HOUR,
            recorded_at=now - 30 * HOUR,
        )
        assert await self._allowed(subject, later)

    async def test_wet_reading_in_last_day_blocks_every_plant(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        now = subject.clock.now()
        healthy = await self._past_calibration(subject)
        reservoir = await self._past_calibration(
            subject, medium=GrowingMedium.clay_pebbles_reservoir
        )
        for pid, kind, level in (
            (healthy, CheckKind.finger_depth, ReadingLevel.wet),
            (reservoir, CheckKind.reservoir, ReadingLevel.fine),
        ):
            assert await self._allowed(subject, pid)
            await arrange.reading(
                pid, kind, level, happened_at=now - 2 * HOUR, recorded_at=now - 2 * HOUR
            )
            assert not await self._allowed(subject, pid)

    async def test_never_within_twelve_hours_of_a_watering(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await self._past_calibration(subject, last_hours_ago=6)
        assert not await self._allowed(subject, pid)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - HOUR,
            recorded_at=now - HOUR,
        )
        assert not await self._allowed(subject, pid)  # not even with a ready reading after it
        assert await self._allowed(
            subject, await self._past_calibration(subject, last_hours_ago=13)
        )

    async def test_an_intake_watering_starts_no_cycle(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.healthy)
        at = subject.clock.now() - timedelta(days=7)
        await arrange.watering(pid, happened_at=at, recorded_at=at, origin=CareOrigin.intake)
        estimate = await subject.impl.estimate(pid)
        assert estimate.no_cycle_yet
        assert estimate.ready_on is not None  # the intake watering seeds the first estimate
        assert (await subject.impl.guarded_advice(pid)).action is DecisionAction.check_first

    # -- readings by medium and class ------------------------------------------------------------

    @pytest.mark.parametrize(
        ("medium", "sensitivity", "kind"),
        [(m, s, k) for (m, s), k in CHECK_FOR.items()],
    )
    async def test_check_kind_follows_medium_and_class(
        self,
        subject: Subject[Engine],
        medium: GrowingMedium,
        sensitivity: WateringSensitivity | None,
        kind: CheckKind,
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(
            medium=medium, sensitivity=sensitivity, status=PlantStatus.critical
        )
        advice = await subject.impl.guarded_advice(pid)
        assert advice.action is DecisionAction.check_first
        assert advice.check_kind is kind
        now = subject.clock.now()
        await arrange.reading(
            pid, kind, READY_LEVEL[kind], happened_at=now - HOUR, recorded_at=now - HOUR
        )
        assert await self._allowed(subject, pid)

    async def test_water_culture_is_never_checked(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(
            medium=GrowingMedium.water_culture, sensitivity=AVG, status=PlantStatus.healthy
        )
        advice = await subject.impl.guarded_advice(pid)
        assert advice.check_kind is None
        assert advice.action is not DecisionAction.check_first

    async def test_wet_clay_pebble_reservoir_reading_means_veto(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(
            medium=GrowingMedium.clay_pebbles_reservoir,
            sensitivity=AVG,
            status=PlantStatus.critical,
        )
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.reservoir,
            ReadingLevel.low,
            happened_at=now - 3 * HOUR,
            recorded_at=now - 3 * HOUR,
        )
        assert await self._allowed(subject, pid)  # "low" is ready
        await arrange.reading(
            pid,
            CheckKind.reservoir,
            ReadingLevel.fine,
            happened_at=now - HOUR,
            recorded_at=now - HOUR,
        )
        assert not await self._allowed(subject, pid)

    async def test_guarded_advice_shape(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(medium=SOIL, sensitivity=None, status=PlantStatus.healthy)
        advice = await subject.impl.guarded_advice(pid)
        assert advice.plant_id == pid
        assert advice.feed in set(FeedAdvice)
        assert EstimateFlag.no_cycle_yet in advice.estimate_flags
        assert EstimateFlag.generic_profile in advice.estimate_flags  # the unknown class
        assert all(not e.is_estimate for e in advice.evidence)
        assert all(e.is_estimate for e in advice.estimates)
        with pytest.raises(NotFound):
            await subject.impl.guarded_advice(PlantId(99999))

    # -- can_complete ----------------------------------------------------------------------------

    async def test_can_complete_fine(self, subject: Subject[Engine]) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await self._critical(subject)
        at = subject.clock.now() - 30 * MIN
        await arrange.reading(
            pid, CheckKind.finger_depth, ReadingLevel.dry, happened_at=at, recorded_at=at
        )
        occ = await arrange.occurrence(pid, TaskKind.water, today_of(subject))
        seen = (await subject.impl.guarded_advice(pid)).care_state_revision
        assert isinstance(await subject.impl.can_complete(occ, seen), Fine)

    async def test_can_complete_already_resolved_names_who(self, subject: Subject[Engine]) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await self._critical(subject)
        occ = await arrange.occurrence(pid, TaskKind.rotate, today_of(subject))
        who = await arrange.resolve(occ)
        result = await subject.impl.can_complete(occ, 0)
        assert isinstance(result, AlreadyResolved)
        assert result.by == who
        assert result.at <= subject.clock.now()

    async def test_can_complete_advice_changed_carries_evidence(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await self._critical(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        occ = await arrange.occurrence(pid, TaskKind.water, today_of(subject))
        seen = (await subject.impl.guarded_advice(pid)).care_state_revision
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.wet,
            happened_at=now - 10 * MIN,
            recorded_at=now - 10 * MIN,
        )
        result = await subject.impl.can_complete(occ, seen)
        assert isinstance(result, AdviceChanged)
        assert result.current_action is not DecisionAction.water
        assert result.evidence

    async def test_can_complete_stale_revision_with_unchanged_advice_is_fine(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await self._critical(subject)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        occ = await arrange.occurrence(pid, TaskKind.water, today_of(subject))
        seen = (await subject.impl.guarded_advice(pid)).care_state_revision
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 10 * MIN,
            recorded_at=now - 10 * MIN,
        )
        assert isinstance(await subject.impl.can_complete(occ, seen), Fine)

    # -- next_check_in_days and the estimator ----------------------------------------------------

    async def test_next_check_in_days_lower_bounds(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        for sensitivity in (WET, AVG, DRY):
            pid = await arrange.plant(
                medium=SOIL, sensitivity=sensitivity, status=PlantStatus.healthy
            )
            interval = (await subject.impl.estimate(pid)).interval_days
            not_ready = await subject.impl.next_check_in_days(pid, ReadingMeaning.not_ready)
            veto = await subject.impl.next_check_in_days(pid, ReadingMeaning.veto)
            assert not_ready >= 1
            assert veto >= 2
            assert not_ready == max(1, int(0.3 * interval + 0.5))
            assert veto == max(2, int(0.5 * interval + 0.5))
            assert await subject.impl.next_check_in_days(pid, ReadingMeaning.ready) == 0

    async def test_estimate_is_labelled_and_orders_the_classes(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        intervals = {}
        for sensitivity in (WET, AVG, DRY):
            pid = await arrange.plant(
                medium=SOIL, sensitivity=sensitivity, status=PlantStatus.healthy
            )
            estimate = await subject.impl.estimate(pid)
            assert estimate.is_estimate
            assert estimate.no_cycle_yet
            assert estimate.learned_factor == 1.0
            assert estimate.interval_days == estimate.unlearned_interval_days
            intervals[sensitivity] = estimate.interval_days
        assert intervals[WET] < intervals[AVG] < intervals[DRY]
        culture = await arrange.plant(
            medium=GrowingMedium.water_culture, sensitivity=AVG, status=PlantStatus.healthy
        )
        assert (await subject.impl.estimate(culture)).interval_days == 7.0

    async def test_learned_factor_comes_from_history_and_is_clamped(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        now = subject.clock.now()
        pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.healthy)
        unlearned = (await subject.impl.estimate(pid)).unlearned_interval_days
        start = now - timedelta(days=40)
        await arrange.watering(pid, happened_at=start, recorded_at=start)
        ready = start + timedelta(days=unlearned / 2)
        await arrange.reading(
            pid, CheckKind.finger_depth, ReadingLevel.dry, happened_at=ready, recorded_at=ready
        )
        second = start + timedelta(days=20)
        await arrange.watering(pid, happened_at=second, recorded_at=second)
        estimate = await subject.impl.estimate(pid)
        assert estimate.learned_factor == pytest.approx(0.5, abs=0.01)  # it dried in half the time
        assert estimate.interval_days == pytest.approx(
            estimate.unlearned_interval_days * 0.5, rel=0.01
        )
        assert 0.5 <= estimate.learned_factor <= 2.0
        again = await subject.impl.estimate(pid)
        assert again == estimate  # derived from history, so the same history gives the same answer

    async def test_cycle_estimates_newest_first(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        now = subject.clock.now()
        pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.healthy)
        ids = []
        for back in (30, 20, 10):
            at = now - timedelta(days=back)
            ids.append(await arrange.watering(pid, happened_at=at, recorded_at=at))
        rows = await subject.impl.cycle_estimates(pid)
        assert [r.watering_id for r in rows] == list(reversed(ids))
        assert all(r.interval_days > 0 for r in rows)
        assert len(await subject.impl.cycle_estimates(pid, limit=2)) == 2

    async def test_evaluation_state_and_evaluate_now(self, subject: Subject[Engine]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        known = await arrange.plant(medium=SOIL, sensitivity=DRY, status=PlantStatus.stressed)
        unknown = await arrange.plant(medium=SOIL, sensitivity=None, status=PlantStatus.healthy)
        state = await subject.impl.evaluation_state(known)
        assert state.plant_id == known
        assert state.watering_sensitivity is DRY
        assert state.status is PlantStatus.stressed
        assert state.local_date == today_of(subject)
        assert (await subject.impl.evaluation_state(unknown)).watering_sensitivity is None
        decision = await subject.impl.evaluate_now(known)
        assert decision.plant_id == known
        assert decision.local_date == today_of(subject)
        assert decision.action is not DecisionAction.water  # a stressed plant with no reading


class EngineWindowsConformance:
    """window_for (every row), snooze_limit, upcoming and the care-day rule, attention."""

    async def _plant(
        self,
        subject: Subject[Engine],
        sensitivity: WateringSensitivity | None = AVG,
        status: PlantStatus = PlantStatus.healthy,
        medium: GrowingMedium = SOIL,
    ) -> PlantId:
        arrange = cast(EngineArrange, subject.arrange)
        return await arrange.plant(medium=medium, sensitivity=sensitivity, status=status)

    async def _window(
        self,
        subject: Subject[Engine],
        pid: PlantId,
        kind: TaskKind,
        origin: TaskOrigin = TaskOrigin.decision,
        due: date | None = None,
    ) -> tuple[int, int]:
        due = due or today_of(subject)
        w = await subject.impl.window_for(kind, origin, pid, due)
        return (w.earliest_on - due).days, (w.latest_on - due).days

    async def test_row_1_ready_reading_watering_is_today_only(
        self, subject: Subject[Engine]
    ) -> None:
        for status in (PlantStatus.healthy, PlantStatus.critical):
            pid = await self._plant(subject, DRY, status)
            assert await self._window(subject, pid, TaskKind.water, TaskOrigin.ready_reading) == (
                0,
                0,
            )

    async def test_row_2_follow_ups_and_pest_items_run_a_day_late(
        self, subject: Subject[Engine]
    ) -> None:
        for status in (PlantStatus.healthy, PlantStatus.stressed):
            pid = await self._plant(subject, AVG, status)
            for kind in (
                TaskKind.follow_up,
                TaskKind.rescue_checkpoint,
                TaskKind.isolate,
                TaskKind.pest_treatment,
                TaskKind.pest_inspection,
                TaskKind.set_traps,
            ):
                assert await self._window(subject, pid, kind, TaskOrigin.pest_protocol) == (0, 1), (
                    kind
                )

    async def test_row_3_trouble_waterings_and_checks_are_zero_width(
        self, subject: Subject[Engine]
    ) -> None:
        for status in (PlantStatus.stressed, PlantStatus.critical):
            for sensitivity in (WET, AVG, DRY):
                pid = await self._plant(subject, sensitivity, status)
                for kind in (TaskKind.water, TaskKind.check):
                    for origin in (
                        TaskOrigin.decision,
                        TaskOrigin.calibration,
                        TaskOrigin.first_check,
                    ):
                        assert await self._window(subject, pid, kind, origin) == (0, 0)

    async def test_trouble_plant_keeps_ordinary_chore_windows(
        self, subject: Subject[Engine]
    ) -> None:
        pid = await self._plant(subject, DRY, PlantStatus.stressed)
        assert await self._window(subject, pid, TaskKind.water) == (0, 0)
        assert await self._window(subject, pid, TaskKind.rotate, TaskOrigin.recurrence) == (-7, 7)

    async def test_rows_4_to_6_healthy_waterings_by_class(self, subject: Subject[Engine]) -> None:
        drought = await self._plant(subject, DRY)
        interval = (await subject.impl.estimate(drought)).interval_days
        late = max(3, int(0.2 * interval + 0.5))
        assert await self._window(subject, drought, TaskKind.water) == (0, late)
        assert await self._window(subject, await self._plant(subject, AVG), TaskKind.water) == (
            -1,
            1,
        )
        assert await self._window(subject, await self._plant(subject, None), TaskKind.water) == (
            -1,
            1,
        )
        assert await self._window(subject, await self._plant(subject, WET), TaskKind.water) == (
            -1,
            0,
        )

    async def test_row_7_reservoir_and_water_change_items(self, subject: Subject[Engine]) -> None:
        for status in (PlantStatus.healthy, PlantStatus.critical):
            pid = await self._plant(subject, AVG, status, GrowingMedium.clay_pebbles_reservoir)
            for kind in (
                TaskKind.reservoir_check,
                TaskKind.refill,
                TaskKind.water_change,
                TaskKind.flush,
            ):
                assert await self._window(subject, pid, kind) == (-1, 1), kind

    async def test_rows_8_and_9_calibration_and_first_checks(
        self, subject: Subject[Engine]
    ) -> None:
        pid = await self._plant(subject, DRY)
        assert await self._window(subject, pid, TaskKind.check, TaskOrigin.calibration) == (0, 1)
        assert await self._window(subject, pid, TaskKind.check, TaskOrigin.first_check) == (0, 1)

    async def test_row_10_healthy_check_uses_its_class_watering_row(
        self, subject: Subject[Engine]
    ) -> None:
        for sensitivity in (WET, AVG, DRY):
            pid = await self._plant(subject, sensitivity)
            assert await self._window(subject, pid, TaskKind.check) == await self._window(
                subject, pid, TaskKind.water
            )

    async def test_row_11_chores_for_every_plant(self, subject: Subject[Engine]) -> None:
        table = {
            TaskKind.rotate: (-7, 7),
            TaskKind.clean_leaves: (-7, 7),
            TaskKind.feed: (-3, 7),
            TaskKind.pest_check: (-5, 5),
            TaskKind.repot_check: (-14, 14),
            TaskKind.intake_question: (0, 14),
        }
        for status in (PlantStatus.healthy, PlantStatus.critical):
            pid = await self._plant(subject, AVG, status)
            for kind, expected in table.items():
                origin = (
                    TaskOrigin.intake_question
                    if kind is TaskKind.intake_question
                    else TaskOrigin.recurrence
                )
                assert await self._window(subject, pid, kind, origin) == expected, kind

    async def test_row_12_starting_values(self, subject: Subject[Engine]) -> None:
        pid = await self._plant(subject, AVG)
        assert await self._window(subject, pid, TaskKind.mist, TaskOrigin.recurrence) == (-3, 3)
        assert await self._window(subject, pid, TaskKind.humidity_care, TaskOrigin.recurrence) == (
            -3,
            3,
        )
        assert await self._window(subject, pid, TaskKind.risk_fix, TaskOrigin.risk_fix) == (0, 6)
        assert await self._window(
            subject, pid, TaskKind.seasonal_advice, TaskOrigin.seasonal_advice
        ) == (0, 6)
        assert await self._window(
            subject, pid, TaskKind.photo_request, TaskOrigin.photo_request
        ) == (0, 6)

    # -- snooze_limit ----------------------------------------------------------------------------

    async def test_snooze_limit_follows_the_class_allowance(self, subject: Subject[Engine]) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        for sensitivity, allowance in ((DRY, 3), (AVG, 1), (None, 1)):
            pid = await self._plant(subject, sensitivity)
            occ = await arrange.occurrence(pid, TaskKind.water, day)
            latest = (
                await subject.impl.window_for(TaskKind.water, TaskOrigin.decision, pid, day)
            ).latest_on
            assert await subject.impl.snooze_limit(occ) == latest + timedelta(days=allowance)

    async def test_snooze_is_not_offered_before_the_window_opens(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        pid = await self._plant(subject, DRY)
        now = await arrange.occurrence(pid, TaskKind.rotate, day, origin=TaskOrigin.recurrence)
        later = await arrange.occurrence(
            pid, TaskKind.rotate, day + timedelta(days=10), origin=TaskOrigin.recurrence
        )
        assert await subject.impl.snooze_limit(now) is not None
        assert await subject.impl.snooze_limit(later) is None  # its window opens on day + 3

    async def test_snooze_is_not_offered_where_the_rules_say(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        wet = await self._plant(subject, WET)
        assert (
            await subject.impl.snooze_limit(await arrange.occurrence(wet, TaskKind.water, day))
            is None
        )
        for status in (PlantStatus.stressed, PlantStatus.critical):
            pid = await self._plant(subject, DRY, status)
            assert (
                await subject.impl.snooze_limit(await arrange.occurrence(pid, TaskKind.water, day))
                is None
            )
        healthy = await self._plant(subject, DRY)
        for kind, origin in (
            (TaskKind.check, TaskOrigin.decision),
            (TaskKind.follow_up, TaskOrigin.diagnosis_follow_up),
            (TaskKind.rescue_checkpoint, TaskOrigin.rescue_checkpoint),
            (TaskKind.pest_treatment, TaskOrigin.pest_protocol),
            (TaskKind.photo_request, TaskOrigin.photo_request),
            (TaskKind.intake_question, TaskOrigin.intake_question),
        ):
            occ = await arrange.occurrence(healthy, kind, day, origin=origin)
            assert await subject.impl.snooze_limit(occ) is None, kind
        reservoir = await self._plant(subject, AVG, medium=GrowingMedium.clay_pebbles_reservoir)
        assert (
            await subject.impl.snooze_limit(
                await arrange.occurrence(reservoir, TaskKind.reservoir_check, day)
            )
            is None
        )

    # -- upcoming and the care-day rule ----------------------------------------------------------

    async def test_upcoming_applies_the_care_day_rule(self, subject: Subject[Engine]) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        waterer = await self._plant(subject, AVG)
        chore = await self._plant(subject, AVG)
        water = await arrange.occurrence(waterer, TaskKind.water, day)
        await arrange.occurrence(chore, TaskKind.rotate, day, origin=TaskOrigin.recurrence)
        result = await subject.impl.upcoming(day, 14)
        assert result.from_date == day
        assert [d.day for d in result.days] == [day + timedelta(days=i) for i in range(14)]
        flags = [d.is_care_day for d in result.days]
        # watering latest day 1, rotate latest day 7, both of a healthy plant: each makes a care day
        # on its latest day, the two after, then every third day (care-rules.md 7.1, QA round)
        assert flags == [i in {1, 2, 3, 6, 7, 8, 9, 12} for i in range(14)]
        assert result.next_care_day == day + timedelta(days=1)
        assert water in result.days[1].occurrence_ids
        assert waterer in result.days[1].plant_ids
        assert result.next_care_day_plant_count >= 1

    async def test_a_chore_alone_makes_no_care_day_before_its_latest_day(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        pid = await self._plant(subject, AVG)
        await arrange.occurrence(pid, TaskKind.rotate, day, origin=TaskOrigin.recurrence)
        result = await subject.impl.upcoming(day, 14)
        assert [d.is_care_day for d in result.days] == [i in {7, 8, 9, 12} for i in range(14)]
        assert result.next_care_day == day + timedelta(days=7)

    async def test_staggered_stale_items_share_one_phase(self, subject: Subject[Engine]) -> None:
        """Final QA round E1: three healthy plants' waterings with latest days 1, 2, 3 are three
        independent phases under a per-item back-off and make every day a care day."""
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        for n in range(3):
            pid = await self._plant(subject, AVG)
            await arrange.occurrence(pid, TaskKind.water, day + timedelta(days=n))
        result = await subject.impl.upcoming(day, 14)
        # each item's own three days (1-5), then one phase from the earliest start: 1 + 5, 8, 11
        assert [d.is_care_day for d in result.days] == [
            i in {1, 2, 3, 4, 5, 6, 9, 12} for i in range(14)
        ]

    async def test_an_item_created_overdue_starts_on_its_creation_day(
        self, subject: Subject[Engine]
    ) -> None:
        """Final QA round E4: created today, four days past its latest day: today, +1, +2, +5, ..."""
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        pid = await self._plant(subject, AVG)
        await arrange.occurrence(pid, TaskKind.water, day - timedelta(days=5))
        result = await subject.impl.upcoming(day, 10)
        assert [d.is_care_day for d in result.days] == [i in {0, 1, 2, 5, 8} for i in range(10)]

    async def test_an_intake_question_never_makes_a_care_day(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        pid = await self._plant(subject, AVG)
        await arrange.occurrence(
            pid,
            TaskKind.intake_question,
            day - timedelta(days=3),
            origin=TaskOrigin.intake_question,
        )
        result = await subject.impl.upcoming(day, 10)
        assert not any(d.is_care_day for d in result.days)

    # -- snooze before the window opens, and chore cadence (care-rules.md 7.11) ---------------------

    async def test_a_snoozed_item_is_not_offered_a_snooze_before_its_day(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        pid = await self._plant(subject, DRY)
        occ = await arrange.occurrence(pid, TaskKind.water, day)
        assert await subject.impl.snooze_limit(occ) is not None
        await arrange.snooze(occ, day + timedelta(days=2))
        assert await subject.impl.snooze_limit(occ) is None

    async def _chore(self, subject: Subject[Engine], kind: TaskKind) -> tuple[PlantId, Occurrence]:
        """A plant with exactly one open recurrence chore of that kind (the real engine makes the
        first one itself; the fake makes none)."""
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await self._plant(subject, AVG)
        if not await arrange.open_of(pid, kind):
            due = today_of(subject) + timedelta(days=3)
            await arrange.occurrence(pid, kind, due, origin=TaskOrigin.recurrence)
        (chore,) = await arrange.open_of(pid, kind)
        return pid, chore

    async def test_set_chore_cadence_checks_permission_plant_and_kind(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await self._plant(subject)
        admin = await arrange.admin()
        with pytest.raises(PermissionDenied):
            await subject.impl.set_chore_cadence(SYSTEM, pid, TaskKind.rotate, ChoreCadence.half)
        with pytest.raises(NotFound):
            await subject.impl.set_chore_cadence(
                admin, PlantId(999_999), TaskKind.rotate, ChoreCadence.half
            )
        with pytest.raises(NotFound):
            await subject.impl.chore_cadences(PlantId(999_999))
        with pytest.raises(ValidationFailed) as bad:
            await subject.impl.set_chore_cadence(admin, pid, TaskKind.water, ChoreCadence.half)
        assert (bad.value.field, bad.value.reason) == ("kind", "not_a_chore")
        assert await subject.impl.chore_cadences(pid) == {}
        with pytest.raises(NotFound):
            await subject.impl.cadence_answered(PlantId(999_999), TaskKind.rotate)
        assert not await subject.impl.cadence_answered(pid, TaskKind.rotate)

    async def test_keep_answers_the_cadence_question_without_a_cadence(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        admin = await arrange.admin()
        pid, _ = await self._chore(subject, TaskKind.rotate)
        assert not await subject.impl.cadence_answered(pid, TaskKind.rotate)
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.normal)
        assert await subject.impl.chore_cadences(pid) == {}
        assert await subject.impl.cadence_answered(pid, TaskKind.rotate)
        assert not await subject.impl.cadence_answered(pid, TaskKind.mist)

    async def test_a_stopped_chore_is_withdrawn_and_none_is_created_until_normal(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        admin = await arrange.admin()
        pid, _ = await self._chore(subject, TaskKind.rotate)
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.stopped)
        assert await subject.impl.chore_cadences(pid) == {TaskKind.rotate: ChoreCadence.stopped}
        assert await arrange.open_of(pid, TaskKind.rotate) == ()
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.normal)
        assert await subject.impl.chore_cadences(pid) == {}
        assert len(await arrange.open_of(pid, TaskKind.rotate)) == 1  # like a first chore

    async def test_half_as_often_doubles_the_interval_of_the_next_chore(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        admin = await arrange.admin()
        pid, before = await self._chore(subject, TaskKind.rotate)
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.half)
        assert await subject.impl.chore_cadences(pid) == {TaskKind.rotate: ChoreCadence.half}
        (moved,) = await arrange.open_of(pid, TaskKind.rotate)
        assert moved.due_on == before.due_on + timedelta(days=14)  # one more interval
        await arrange.resolve(moved.id)
        (after,) = await arrange.open_of(pid, TaskKind.rotate)
        assert after.due_on == moved.due_on + timedelta(days=28)  # 14 days doubled
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.normal)
        await arrange.resolve(after.id)
        (normal,) = await arrange.open_of(pid, TaskKind.rotate)
        # back to normal moved the open one back by the extra interval (rule 13), so its successor
        # lands where the doubled one was
        assert normal.due_on == after.due_on

    async def test_a_chore_that_does_not_apply_makes_no_next_one(
        self, subject: Subject[Engine]
    ) -> None:
        """Recurrence asks where the kind applies: mist only when it helps, feeding in the feeding
        months, nothing for the unknown class (engine.md rule 1.13, care-rules.md 7.11)."""
        arrange = cast(CompletionArrange, subject.arrange)
        for kind in (
            TaskKind.mist,
            TaskKind.feed,
        ):  # the generic profile: misting does not help; December
            pid, chore = await self._chore(subject, kind)
            await arrange.resolve(chore.id)
            assert await arrange.open_of(pid, kind) == (), kind
        unknown = await self._plant(subject, None)
        due = today_of(subject) + timedelta(days=3)
        await arrange.occurrence(unknown, TaskKind.rotate, due, origin=TaskOrigin.recurrence)
        (rotate,) = await arrange.open_of(unknown, TaskKind.rotate)
        await arrange.resolve(rotate.id)
        assert await arrange.open_of(unknown, TaskKind.rotate) == ()
        pid, chore = await self._chore(subject, TaskKind.rotate)  # the control: it applies
        await arrange.resolve(chore.id)
        assert len(await arrange.open_of(pid, TaskKind.rotate)) == 1

    async def test_half_as_often_supersedes_a_chore_whose_kind_does_not_apply_on_the_new_day(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        admin = await arrange.admin()
        pid, _ = await self._chore(subject, TaskKind.feed)  # December: no feeding month
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.feed, ChoreCadence.half)
        assert await arrange.open_of(pid, TaskKind.feed) == ()

    async def test_back_to_normal_from_half_moves_the_open_chore_back_by_the_extra_interval(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        admin = await arrange.admin()
        pid, before = await self._chore(subject, TaskKind.rotate)
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.half)
        (halved,) = await arrange.open_of(pid, TaskKind.rotate)
        assert halved.due_on == before.due_on + timedelta(days=14)
        await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.normal)
        (back,) = await arrange.open_of(pid, TaskKind.rotate)
        assert back.id == before.id and back.due_on == before.due_on  # never before today
        assert back.earliest_on <= back.due_on <= back.latest_on

    async def test_stopping_and_resuming_twice_on_one_day_makes_a_chore_each_time(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        admin = await arrange.admin()
        pid, _ = await self._chore(subject, TaskKind.rotate)
        for _ in range(2):
            await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.stopped)
            assert await arrange.open_of(pid, TaskKind.rotate) == ()
            await subject.impl.set_chore_cadence(admin, pid, TaskKind.rotate, ChoreCadence.normal)
            assert len(await arrange.open_of(pid, TaskKind.rotate)) == 1

    async def test_upcoming_lists_two_intake_questions_at_most_on_a_care_day(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        plants = [await self._plant(subject, AVG) for _ in range(4)]
        stressed = await self._plant(subject, AVG, PlantStatus.stressed)  # a care day every day
        water = await arrange.occurrence(stressed, TaskKind.water, day)
        questions = [
            await arrange.occurrence(
                p, TaskKind.intake_question, day, origin=TaskOrigin.intake_question
            )
            for p in plants
        ]
        today_row = (await subject.impl.upcoming(day)).days[0]
        assert today_row.is_care_day and water in today_row.occurrence_ids
        assert sum(1 for q in questions if q in today_row.occurrence_ids) == 2

    async def test_upcoming_lists_every_active_plant_with_estimates_marked(
        self, subject: Subject[Engine]
    ) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        with_task = await self._plant(subject, AVG)
        without = await self._plant(subject, DRY)
        await arrange.occurrence(with_task, TaskKind.water, day)
        result = await subject.impl.upcoming(day)
        rows = {p.plant_id: p for p in result.plants}
        assert set(rows) == {with_task, without}
        assert rows[with_task].occurrence_id is not None
        assert not rows[with_task].is_estimate
        assert rows[without].occurrence_id is None
        assert rows[without].is_estimate
        dated = [p.next_on for p in result.plants if p.next_on is not None]
        assert dated == sorted(dated)

    # -- attention -------------------------------------------------------------------------------

    async def test_attention_ordering(self, subject: Subject[Engine]) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        day = today_of(subject)
        healthy = await self._plant(subject, AVG)
        quiet = await self._plant(subject, AVG)
        stressed = await self._plant(subject, AVG, PlantStatus.stressed)
        critical = await self._plant(subject, AVG, PlantStatus.critical)
        overdue_once = await self._plant(subject, AVG)
        overdue_twice = await self._plant(subject, AVG)
        past = day - timedelta(days=10)
        await arrange.occurrence(overdue_once, TaskKind.water, past)
        await arrange.occurrence(overdue_twice, TaskKind.water, past)
        await arrange.occurrence(overdue_twice, TaskKind.rotate, past, origin=TaskOrigin.recurrence)
        items = await subject.impl.attention()
        order = [i.plant_id for i in items]
        assert order == [critical, stressed, overdue_twice, overdue_once]
        assert healthy not in order and quiet not in order
        assert [i.rank for i in items] == [1, 2, 3, 4]
        assert items[2].overdue_count == 2
        assert items[0].status is PlantStatus.critical


class CareGuardConformance:
    """CareGuard.water_allowed and can_complete."""

    async def test_water_allowed_with_a_reading_not_yet_committed(
        self, subject: Subject[CareGuard]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.critical)
        now = subject.clock.now()
        assert not await subject.impl.water_allowed(pid)
        ready = factories.reading(
            99,
            int(pid),
            check_kind=CheckKind.finger_depth,
            level=ReadingLevel.dry,
            meaning=ReadingMeaning.ready,
            happened_at=now,
        ).model_copy(update={"recorded_at": now})
        assert await subject.impl.water_allowed(pid, with_reading=ready)
        assert not await subject.impl.water_allowed(pid)  # nothing was written
        wet = ready.model_copy(update={"level": ReadingLevel.wet, "meaning": ReadingMeaning.veto})
        assert not await subject.impl.water_allowed(pid, with_reading=wet)
        not_ready = ready.model_copy(
            update={"level": ReadingLevel.moist, "meaning": ReadingMeaning.not_ready}
        )
        assert not await subject.impl.water_allowed(pid, with_reading=not_ready)

    async def test_water_allowed_follows_stored_readings(self, subject: Subject[CareGuard]) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.critical)
        at = subject.clock.now() - HOUR
        await arrange.reading(
            pid, CheckKind.finger_depth, ReadingLevel.dry, happened_at=at, recorded_at=at
        )
        assert await subject.impl.water_allowed(pid)
        later = subject.clock.now() - 10 * MIN
        await arrange.reading(
            pid, CheckKind.finger_depth, ReadingLevel.wet, happened_at=later, recorded_at=later
        )
        assert not await subject.impl.water_allowed(pid)

    async def test_water_allowed_for_a_reservoir_plant_means_refill(
        self, subject: Subject[CareGuard]
    ) -> None:
        arrange = cast(EngineArrange, subject.arrange)
        pid = await arrange.plant(
            medium=GrowingMedium.clay_pebbles_reservoir,
            sensitivity=AVG,
            status=PlantStatus.critical,
        )
        at = subject.clock.now() - HOUR
        await arrange.reading(
            pid, CheckKind.reservoir, ReadingLevel.empty, happened_at=at, recorded_at=at
        )
        assert await subject.impl.water_allowed(pid)

    async def test_can_complete_outcomes(self, subject: Subject[CareGuard]) -> None:
        arrange = cast(CompletionArrange, subject.arrange)
        pid = await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.critical)
        now = subject.clock.now()
        await arrange.reading(
            pid,
            CheckKind.finger_depth,
            ReadingLevel.dry,
            happened_at=now - 40 * MIN,
            recorded_at=now - 40 * MIN,
        )
        occ = await arrange.occurrence(pid, TaskKind.water, today_of(subject))
        assert isinstance(
            await subject.impl.can_complete(occ, 10**6), Fine
        )  # same revision the guard sees
        resolved = await arrange.occurrence(
            pid, TaskKind.rotate, today_of(subject), origin=TaskOrigin.recurrence
        )
        who = await arrange.resolve(resolved)
        gone = await subject.impl.can_complete(resolved, 0)
        assert isinstance(gone, AlreadyResolved) and gone.by == who


class DecisionStoreConformance:
    """DecisionStore: the currency rule, history, for_date and coverage."""

    async def _store(
        self,
        subject: Subject[DecisionStore],
        pid: PlantId,
        *,
        on: date | None = None,
        review_days: int = 7,
        action: DecisionAction = DecisionAction.check_first,
        source: DecisionSource = DecisionSource.fallback,
    ) -> DecisionId:
        arrange = cast(DecisionArrange, subject.arrange)
        day = on or today_of(subject)
        decision = factories.decision(
            1, int(pid), action=action, local_date=day, source=source, review_days=review_days
        )
        return await arrange.store(decision)

    async def _plant(self, subject: Subject[DecisionStore]) -> PlantId:
        arrange = cast(DecisionArrange, subject.arrange)
        return await arrange.plant(medium=SOIL, sensitivity=AVG, status=PlantStatus.healthy)

    async def test_current_for_the_day_it_was_made(self, subject: Subject[DecisionStore]) -> None:
        pid = await self._plant(subject)
        day = today_of(subject)
        stored = await self._store(subject, pid)
        current = await subject.impl.current(pid, day)
        assert current is not None and current.id == stored
        assert await subject.impl.current(pid, day - timedelta(days=1)) is None

    async def test_current_until_the_review_date_while_the_plant_is_unchanged(
        self, subject: Subject[DecisionStore]
    ) -> None:
        pid = await self._plant(subject)
        day = today_of(subject)
        stored = await self._store(subject, pid, review_days=3)
        for offset in (1, 2):
            current = await subject.impl.current(pid, day + timedelta(days=offset))
            assert current is not None and current.id == stored
        assert (
            await subject.impl.current(pid, day + timedelta(days=3)) is None
        )  # review day: due again

    async def test_a_changed_plant_ends_a_carried_decision(
        self, subject: Subject[DecisionStore]
    ) -> None:
        arrange = cast(DecisionArrange, subject.arrange)
        pid = await self._plant(subject)
        day = today_of(subject)
        await self._store(subject, pid, review_days=7)
        assert await subject.impl.current(pid, day + timedelta(days=1)) is not None
        at = subject.clock.now() - MIN
        await arrange.reading(
            pid, CheckKind.finger_depth, ReadingLevel.dry, happened_at=at, recorded_at=at
        )
        assert await subject.impl.current(pid, day + timedelta(days=1)) is None
        assert await subject.impl.current(pid, day) is not None  # made for that day: still current

    async def test_a_newer_decision_of_the_day_supersedes_the_older(
        self, subject: Subject[DecisionStore]
    ) -> None:
        pid = await self._plant(subject)
        day = today_of(subject)
        first = await self._store(subject, pid, action=DecisionAction.check_first)
        second = await self._store(subject, pid, action=DecisionAction.skip)
        assert first != second
        current = await subject.impl.current(pid, day)
        assert current is not None and current.id == second
        history = await subject.impl.history(pid)
        assert [d.id for d in history] == [second, first]  # newest first, superseded included
        assert history[1].superseded_at is not None
        assert len(await subject.impl.history(pid, limit=1)) == 1

    async def test_for_date_lists_decisions_made_for_that_date(
        self, subject: Subject[DecisionStore]
    ) -> None:
        a, b = await self._plant(subject), await self._plant(subject)
        day = today_of(subject)
        await self._store(subject, a)
        await self._store(subject, b, on=day + timedelta(days=1))
        assert [d.plant_id for d in await subject.impl.for_date(day)] == [a]
        assert [d.plant_id for d in await subject.impl.for_date(day + timedelta(days=1))] == [b]

    async def test_all_covered(self, subject: Subject[DecisionStore]) -> None:
        a, b = await self._plant(subject), await self._plant(subject)
        day = today_of(subject)
        assert not await subject.impl.all_covered(day)
        await self._store(subject, a)
        assert not await subject.impl.all_covered(day)
        await self._store(subject, b, source=DecisionSource.failure_default)
        assert await subject.impl.all_covered(day)
        assert not await subject.impl.all_covered(day + timedelta(days=30))


class JobRunnerConformance:
    """JobRunner: run keys, catch-up, clock changes, after, isolation, next_due, run_now."""

    DAY = date(2026, 12, 1)  # a Tuesday

    @staticmethod
    def _recorder() -> tuple[list[tuple[str, datetime]], JobFn, JobFn]:
        calls: list[tuple[str, datetime]] = []

        def make(name: str) -> JobFn:
            async def job(now: datetime) -> None:
                calls.append((name, now))

            return job

        return calls, make("a"), make("b")

    async def _setup(self, subject: Subject[JobRunner]) -> JobRunnerArrange:
        arrange = cast(JobRunnerArrange, subject.arrange)
        await arrange.set_time_zone("Europe/Berlin")
        return arrange

    async def test_daily_job_runs_once_per_local_date(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", Daily(time(7, 0)), (), a)
        await subject.impl.run_due(local(self.DAY, 6, 59))
        assert calls == []
        await subject.impl.run_due(local(self.DAY, 7, 0))
        await subject.impl.run_due(local(self.DAY, 7, 1))
        await subject.impl.run_due(local(self.DAY, 23, 0))
        assert len(calls) == 1
        await subject.impl.run_due(local(self.DAY + timedelta(days=1), 7, 0))
        assert len(calls) == 2

    async def test_a_late_start_catches_up_the_same_date(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", Daily(time(7, 0)), (), a)
        await subject.impl.run_due(local(self.DAY, 15, 0))
        assert len(calls) == 1
        await subject.impl.run_due(local(self.DAY, 15, 1))
        assert len(calls) == 1

    async def test_setting_ref_is_read_at_each_check(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", Daily(SettingRef("evaluation_time")), (), a)
        await arrange.set_setting("evaluation_time", time(7, 0))
        await subject.impl.run_due(local(self.DAY, 6, 0))
        assert calls == []
        await arrange.set_setting("evaluation_time", time(6, 30))  # still ahead: applies today
        await subject.impl.run_due(local(self.DAY, 6, 29))
        assert calls == []
        await subject.impl.run_due(local(self.DAY, 6, 30))
        assert len(calls) == 1

    async def test_weekly_and_monthly_schedules(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        calls, a, b = self._recorder()
        arrange.add("a", Weekly(1, time(7, 0)), (), a)  # Mondays
        arrange.add("b", Monthly(31, time(7, 0)), (), b)  # the last day of a shorter month
        for offset in range(0, 6):  # Tue 1 Dec .. Sun 6 Dec
            await subject.impl.run_due(local(self.DAY + timedelta(days=offset), 12, 0))
        assert calls == []
        await subject.impl.run_due(local(date(2026, 12, 7), 12, 0))
        assert [n for n, _ in calls] == ["a"]
        await subject.impl.run_due(local(date(2026, 12, 30), 12, 0))
        assert [n for n, _ in calls] == ["a"]
        await subject.impl.run_due(local(date(2026, 12, 31), 12, 0))
        assert [n for n, _ in calls] == ["a", "b"]
        # November has 30 days: day 31 means the 30th
        calls.clear()
        await subject.impl.run_due(local(date(2027, 2, 27), 12, 0))
        await subject.impl.run_due(local(date(2027, 2, 28), 12, 0))
        assert [n for n, _ in calls] == ["b"]

    async def test_interval_slots_are_aligned_to_the_epoch(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", Interval(3600), (), a)
        base = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        await subject.impl.run_due(base + 10 * MIN)
        await subject.impl.run_due(base + 50 * MIN)
        assert len(calls) == 1
        await subject.impl.run_due(base + 60 * MIN)
        assert len(calls) == 2

    async def test_every_tick_jobs_run_on_every_call(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", EveryTick(), (), a)
        now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
        await subject.impl.run_due(now)
        await subject.impl.run_due(now)
        await subject.impl.run_due(now + timedelta(seconds=30))
        assert len(calls) == 3

    async def test_a_time_that_does_not_exist_runs_at_the_next_valid_minute(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", Daily(time(2, 30)), (), a)
        spring = datetime(
            2027, 3, 28, 0, 59, tzinfo=UTC
        )  # 01:59 local; 02:00 jumps to 03:00 at 01:00 UTC
        await subject.impl.run_due(spring)
        assert calls == []
        await subject.impl.run_due(spring + MIN)  # 03:00 local
        assert len(calls) == 1

    async def test_a_time_that_occurs_twice_runs_at_its_first_occurrence_only(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, a, _ = self._recorder()
        arrange.add("a", Daily(time(2, 30)), (), a)
        first = datetime(
            2026, 10, 25, 0, 30, tzinfo=UTC
        )  # 02:30 CEST; 03:00 CEST falls back to 02:00 CET
        await subject.impl.run_due(first - MIN)
        assert calls == []
        await subject.impl.run_due(first)
        assert len(calls) == 1
        await subject.impl.run_due(first + HOUR)  # 02:30 CET, the second one
        assert len(calls) == 1
        await subject.impl.run_due(datetime(2026, 10, 26, 6, 0, tzinfo=UTC))
        assert len(calls) == 2

    async def test_after_orders_jobs_of_the_same_date(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        calls, a, b = self._recorder()
        arrange.add("b", Daily(time(7, 0)), ("a",), b)  # registered first, runs second
        arrange.add("a", Daily(time(7, 0)), (), a)
        await subject.impl.run_due(local(self.DAY, 7, 0))
        assert [n for n, _ in calls] == ["a", "b"]

    async def test_after_waits_thirty_minutes_then_runs_anyway(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, a, b = self._recorder()
        arrange.add("a", Daily(time(9, 0)), (), a)
        arrange.add("b", Daily(time(7, 0)), ("a",), b)
        await subject.impl.run_due(local(self.DAY, 7, 0))
        await subject.impl.run_due(local(self.DAY, 7, 29))
        assert calls == []
        await subject.impl.run_due(local(self.DAY, 7, 30))
        assert [n for n, _ in calls] == ["b"]

    async def test_after_a_job_nobody_registered_is_ignored(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, _, b = self._recorder()
        arrange.add("b", Daily(time(7, 0)), ("ghost",), b)
        await subject.impl.run_due(local(self.DAY, 7, 0))
        assert [n for n, _ in calls] == ["b"]

    async def test_a_failing_job_is_isolated_and_not_rerun(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, _, b = self._recorder()
        attempts: list[int] = []

        async def boom(now: datetime) -> None:
            attempts.append(1)
            raise RuntimeError("boom")

        arrange.add("boom", Daily(time(7, 0)), (), boom)
        arrange.add("b", Daily(time(7, 0)), (), b)
        await subject.impl.run_due(local(self.DAY, 7, 0))  # never raises
        assert [n for n, _ in calls] == ["b"]
        await subject.impl.run_due(local(self.DAY, 7, 1))
        assert attempts == [1]
        assert await subject.impl.run_now("boom", local(self.DAY, 7, 2)) is JobOutcome.failed

    async def test_run_now_runs_once_and_ignores_the_schedule(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        calls, a, b = self._recorder()
        arrange.add("a", Daily(time(23, 0)), (), a)
        arrange.add("b", Daily(time(23, 0)), ("a",), b)
        now = local(self.DAY, 8, 0)
        assert (
            await subject.impl.run_now("b", now) is JobOutcome.ok
        )  # honours after without waiting
        assert [n for n, _ in calls] == ["b"]
        assert await subject.impl.run_now("b", now + MIN) is JobOutcome.ok
        assert [n for n, _ in calls] == ["b"]  # the recorded outcome, not a second run

    async def test_next_due(self, subject: Subject[JobRunner]) -> None:
        arrange = await self._setup(subject)
        assert await subject.impl.next_due(local(self.DAY, 6, 0)) is None
        _calls, a, b = self._recorder()
        arrange.add("a", Daily(time(7, 0)), (), a)
        assert await subject.impl.next_due(local(self.DAY, 6, 0)) == local(self.DAY, 7, 0)
        assert await subject.impl.next_due(local(self.DAY, 7, 0)) == local(
            self.DAY + timedelta(days=1), 7, 0
        )
        arrange.add("b", Interval(3600), (), b)
        base = datetime(2026, 12, 1, 5, 10, tzinfo=UTC)  # 06:10 local
        assert await subject.impl.next_due(base) == datetime(2026, 12, 1, 6, 0, tzinfo=UTC)

    async def test_next_due_uses_wake_hints_of_every_tick_jobs(
        self, subject: Subject[JobRunner]
    ) -> None:
        arrange = await self._setup(subject)
        _, a, b = self._recorder()
        hint = datetime(2026, 12, 1, 5, 20, tzinfo=UTC)

        async def wake(now: datetime) -> datetime | None:
            return hint

        arrange.add("ticker", EveryTick(), (), a, wake=wake)
        arrange.add("silent", EveryTick(), (), b)
        assert await subject.impl.next_due(datetime(2026, 12, 1, 5, 0, tzinfo=UTC)) == hint
