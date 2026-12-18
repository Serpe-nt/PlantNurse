"""CareWindowsPart: window_for, snooze_limit, upcoming and attention (engine.md section 4)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import (
    AttentionItem,
    CareWindow,
    Engine,
    PlantUpcoming,
    Upcoming,
    UpcomingDay,
)
from plantnurse.domain.enums import (
    AttentionReason,
    ChoreCadence,
    DecisionAction,
    EvidenceKind,
    GrowingMedium,
    PlantStatus,
    ProfileSource,
    TaskKind,
    TaskOrigin,
    TaskState,
    WateringSensitivity,
)
from plantnurse.domain.ids import OccurrenceId, PlantId
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.services import Care, Household, Inventory, Occurrence, Plant, Tasks
from plantnurse.engine.care_windows import constants as k
from plantnurse.engine.care_windows import windows
from plantnurse.engine.care_windows.cadence import Cadences
from plantnurse.engine.care_windows.care_days import cap_intake, care_days
from plantnurse.engine.guards.facts import Deps

if TYPE_CHECKING:
    from plantnurse.engine.care_windows.planner import Planner

_ORDER = {PlantStatus.critical: 0, PlantStatus.stressed: 1, PlantStatus.healthy: 2}


class CareWindowsImpl:
    """The four methods of CareWindowsPart, over the services' protocols and the Engine."""

    def __init__(self, container: Container) -> None:
        self.deps = Deps(container)

    async def sensitivity_of(self, plant: Plant) -> WateringSensitivity | None:
        """The plant's watering class (engine.md Engine rule 12); None is the unknown class."""
        species = self.deps.opt(SpeciesKnowledge)
        if species is None or plant.species_key is None:
            return None
        profile = await species.get(plant.species_key)
        if profile is None or profile.source is ProfileSource.generic:
            return None
        return profile.watering_sensitivity

    async def window_for(
        self, kind: TaskKind, origin: TaskOrigin, plant_id: PlantId, due_on: date
    ) -> CareWindow:
        plant = await self.deps.get(Inventory).plant(plant_id)
        interval = 0.0
        if windows.needs_interval(kind, origin, plant.status):
            interval = (await self.deps.get(Engine).estimate(plant_id)).interval_days
        early, late = windows.window_offsets(
            kind, origin, plant.status, await self.sensitivity_of(plant), interval
        )
        return CareWindow(
            earliest_on=due_on + timedelta(days=early), latest_on=due_on + timedelta(days=late)
        )

    async def snooze_limit(self, occurrence_id: OccurrenceId) -> date | None:
        """Original latest day + the class allowance (so repeated snoozes never extend an item past
        the first limit); None where snooze is not offered, before the window opens, or when tomorrow is
        already past the limit."""
        occ = await self.deps.get(Tasks).get(occurrence_id)
        if (
            occ.state not in (TaskState.open, TaskState.snoozed)
            or occ.kind in windows.NO_SNOOZE_KINDS
        ):
            return None
        plant = await self.deps.get(Inventory).plant(occ.plant_id)
        if plant.status is not PlantStatus.healthy:
            return None
        limit = occ.original_latest_on + timedelta(
            days=windows.snooze_allowance(await self.sensitivity_of(plant))
        )
        today = await self.deps.today()
        if today < occ.earliest_on:  # window not open (a snoozed item's opens at snoozed_until)
            return None
        return limit if today + timedelta(days=1) <= limit else None

    async def chore_cadences(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]:
        return await self._planner().chore_cadences(plant_id)

    async def cadence_answered(self, plant_id: PlantId, kind: TaskKind) -> bool:
        return await self._planner().cadence_answered(plant_id, kind)

    async def set_chore_cadence(
        self, actor: Actor, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence
    ) -> None:
        await self._planner().set_chore_cadence(actor, plant_id, kind, cadence)

    def _planner(self) -> Planner:
        from plantnurse.engine.care_windows.planner import (
            Planner,  # the planner imports this module
        )

        return Planner(self.deps.container, self)

    async def _lapsing(self, items: list[Occurrence]) -> frozenset[OccurrenceId]:
        """Items that planning will lapse next (left in 3 delivered care messages): no care day of theirs."""
        # deferred: nudge_planning imports this package
        from plantnurse.engine.nudge_planning.lapse import lapsing_items

        store = self.deps.opt(NudgeStore)
        cut_over = await Cadences(self.deps.container).lapse_since()
        if store is None or cut_over is None:  # no planning has applied the rule yet
            return frozenset()
        lapsing = await lapsing_items(
            store, self.deps.opt(CareAdvisor), items, await self.deps.today(), cut_over
        )
        return frozenset(o.id for o in lapsing)

    async def _carried_days(self, items: list[Occurrence], from_date: date, days: int) -> set[date]:
        """Days that planning makes a care day because yesterday's message missed the cut-off."""
        from plantnurse.engine.nudge_planning.lapse import carried_ids

        store = self.deps.opt(NudgeStore)
        if store is None:
            return set()
        today, open_ids = await self.deps.today(), {o.id for o in items}
        out: set[date] = set()
        for offset in range(days):
            day = from_date + timedelta(days=offset)
            if day - timedelta(days=1) <= today and open_ids & await carried_ids(store, day):
                out.add(day)
        return out

    async def _open_items(self) -> tuple[tuple[Plant, ...], list[Occurrence]]:
        plants = tuple(sorted(await self.deps.get(Inventory).plants(), key=lambda p: p.id))
        active = {p.id for p in plants}
        items = [o for o in await self.deps.get(Tasks).open_all() if o.plant_id in active]
        return plants, items

    async def upcoming(self, from_date: date, days: int = 14) -> Upcoming:
        plants, everything = await self._open_items()
        lapsing = await self._lapsing(everything)
        items = [o for o in everything if o.id not in lapsing]
        drought: set[OccurrenceId] = set()
        for plant in plants:
            if await self.sensitivity_of(plant) is WateringSensitivity.drought_tolerant:
                drought.update(
                    o.id for o in items if o.plant_id == plant.id and o.kind is TaskKind.water
                )
        household = self.deps.opt(Household)
        preferred = (await household.settings()).preferred_care_days if household else ()
        healthy = frozenset(p.id for p in plants if p.status is PlantStatus.healthy)
        care = set(
            care_days(
                items,
                preferred,
                from_date,
                days,
                drought_waterings=frozenset(drought),
                healthy_plants=healthy,
                zone=await self.deps.zone(),
            )
        )
        care |= await self._carried_days(items, from_date, days)
        out: list[UpcomingDay] = []
        for offset in range(days):
            day = from_date + timedelta(days=offset)
            rows = (
                cap_intake(
                    sorted(
                        (
                            o
                            for o in items
                            if o.includes(day)
                            or (
                                o.latest_on < day
                                and (o.snoozed_until is None or day >= o.snoozed_until)
                            )
                        ),
                        key=lambda o: o.id,
                    ),
                    k.INTAKE_PER_MESSAGE,
                )
                if day in care
                else []
            )
            out.append(
                UpcomingDay(
                    day=day,
                    is_care_day=day in care,
                    plant_ids=tuple(sorted({o.plant_id for o in rows})),
                    occurrence_ids=tuple(o.id for o in rows),
                )
            )
        first = next((d for d in out if d.is_care_day), None)
        rows_by_plant = [await self._next_for(p, everything) for p in plants]
        rows_by_plant.sort(key=lambda r: (r.next_on is None, r.next_on or date.max, r.plant_id))
        return Upcoming(
            from_date=from_date,
            days=tuple(out),
            next_care_day=first.day if first else None,
            next_care_day_plant_count=len(first.plant_ids) if first else 0,
            plants=tuple(rows_by_plant),
        )

    async def _next_for(self, plant: Plant, items: list[Occurrence]) -> PlantUpcoming:
        """The earliest open occurrence, else the estimator's date (labelled an estimate)."""
        mine = sorted(
            (o for o in items if o.plant_id == plant.id),
            key=lambda o: (o.snoozed_until or o.due_on, o.id),
        )
        if mine:
            first = mine[0]
            return PlantUpcoming(
                plant_id=plant.id,
                next_kind=first.kind,
                next_on=first.snoozed_until or first.due_on,
                occurrence_id=first.id,
                is_estimate=False,
            )
        engine = self.deps.get(Engine)
        ready_on = (await engine.estimate(plant.id)).ready_on
        if ready_on is not None:  # an overdue estimate reads as today, as the guarded advice does
            ready_on = max(ready_on, await self.deps.today())
        if (await self.deps.get(Care).care_cycle(plant.id)).readings:
            # a ready reading that decides replaces the date estimated before it: the advice says which
            advice = await engine.guarded_advice(plant.id)
            reading_first = (
                bool(advice.evidence) and advice.evidence[0].kind is EvidenceKind.reading
            )
            if advice.action is DecisionAction.water and reading_first and advice.next_on:
                ready_on = advice.next_on
        kind = (
            TaskKind.refill
            if plant.medium is GrowingMedium.clay_pebbles_reservoir
            else TaskKind.water
        )
        return PlantUpcoming(
            plant_id=plant.id,
            next_kind=kind if ready_on else None,
            next_on=ready_on,
            occurrence_id=None,
            is_estimate=True,
        )

    async def attention(self) -> tuple[AttentionItem, ...]:
        """Engine.attention: critical, then stressed, then healthy plants with something wrong; then
        more overdue items, more open urgent alerts, more open risks; then nickname, then ID."""
        plants, items = await self._open_items()
        today = await self.deps.today()
        advisor, nudges = self.deps.opt(CareAdvisor), self.deps.opt(NudgeStore)
        risks = await advisor.open_risks() if advisor else ()
        alerts = await nudges.open_alerts(today) if nudges else ()
        rows = []
        for plant in plants:
            overdue = sum(1 for o in items if o.plant_id == plant.id and o.latest_on < today)
            n_alerts = sum(
                1
                for n in alerts
                if n.plant_id == plant.id or plant.id in getattr(n.content, "plant_ids", ())
            )
            n_risks = sum(1 for r in risks if r.plant_id == plant.id)
            reasons = (
                *((AttentionReason.critical,) if plant.status is PlantStatus.critical else ()),
                *((AttentionReason.stressed,) if plant.status is PlantStatus.stressed else ()),
                *((AttentionReason.overdue,) if overdue else ()),
                *((AttentionReason.urgent_alert,) if n_alerts else ()),
                *((AttentionReason.risk,) if n_risks else ()),
            )
            if reasons:
                rows.append((plant, overdue, n_alerts, n_risks, reasons))
        rows.sort(key=lambda r: (_ORDER[r[0].status], -r[1], -r[2], -r[3], r[0].nickname, r[0].id))
        return tuple(
            AttentionItem(
                plant_id=p.id,
                rank=rank,
                status=p.status,
                overdue_count=overdue,
                open_urgent_alerts=n_alerts,
                open_risks=n_risks,
                reasons=reasons,
            )
            for rank, (p, overdue, n_alerts, n_risks, reasons) in enumerate(rows, start=1)
        )
