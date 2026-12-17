"""The monthly health report, its announcement and its badge (care-advisor.md section 8)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, time
from typing import Any, cast

from plantnurse.care.copy import CARE
from plantnurse.care.deps import PACKAGE, Deps
from plantnurse.care.store import Store
from plantnurse.care.wording import EN, month_name
from plantnurse.domain import events as ev
from plantnurse.domain.care_advisor import (
    MonthlyReport,
    ReportNotice,
    ReportPlant,
    ReportRisk,
    ReportStatusChange,
)
from plantnurse.domain.enums import ComparisonOutcome, Language, PlantStatus, ReportTrend, TaskState
from plantnurse.domain.errors import NotFound, Refused, ValidationFailed
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.services import HealthLogEntry, Plant
from plantnurse.state import JsonValue

MONTH = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")


def month_bounds(month: str) -> tuple[date, date]:
    """First day of the month and of the next one."""
    found = MONTH.fullmatch(month)
    if found is None:
        raise ValidationFailed("month", "format")
    year, mon = int(found.group(1)), int(found.group(2))
    return date(year, mon, 1), date(year + (mon == 12), mon % 12 + 1, 1)


def trend_counts(plants: Iterable[ReportPlant]) -> dict[str, int]:
    """Plants per trend, by trend value: the figures of the headline (kept apart: a purge never changes them)."""
    found = Counter(p.trend for p in plants)
    return {t.value: found[t] for t in ReportTrend}


def headline(lang: Language, month: str, counts: Mapping[str, int]) -> str:
    """The report's one line, composed from its month and its three trend counts."""
    first, _ = month_bounds(month)
    return CARE.t(
        lang,
        "report.headline",
        month=month_name(lang, first.month),
        recovering=counts[ReportTrend.recovering.value],
        stable=counts[ReportTrend.stable.value],
        declining=counts[ReportTrend.declining.value],
    )


def status_at(plant: Plant, history: list[HealthLogEntry], at: datetime) -> PlantStatus:
    """The status just before an instant, from the status-change log (oldest first); the plant's own when it has none."""
    if not history:
        return plant.status
    status = history[0].old_status or plant.status
    for entry in history:
        if (
            entry.happened_at < at and entry.new_status is not None
        ):  # a change at `at` belongs to the month that starts there
            status = entry.new_status
    return status


class Reports:
    def __init__(self, deps: Deps, store: Store) -> None:
        self.d = deps
        self.s = store

    async def _stored(self, month: str) -> MonthlyReport | None:
        raw = await self.d.sget(f"report:{month}")
        return MonthlyReport.model_validate(raw) if raw is not None else None

    async def build(self, month: str) -> MonthlyReport:
        first, nxt = month_bounds(month)
        stored = await self._stored(month)
        if stored is not None:
            return stored
        if await self.d.today() < nxt:
            raise Refused("month_not_over")
        zone = await self.d.zone()
        start_at = datetime.combine(first, time(0), tzinfo=zone)
        end_at = datetime.combine(nxt, time(0), tzinfo=zone)

        def inside(at: datetime) -> bool:
            return start_at <= at < end_at

        previous = await self._stored(
            f"{first.year - (first.month == 1)}-{(first.month - 2) % 12 + 1:02d}"
        )
        declined_before = (
            {r.plant_id for r in previous.plants if r.trend is ReportTrend.declining}
            if previous
            else set()
        )
        plants: list[ReportPlant] = []
        changes: list[ReportStatusChange] = []
        health = self.d.health
        # archived is judged at the end of the month, so a late catch-up build keeps a plant archived since
        for plant in sorted(
            await self.d.inventory.plants(include_archived=True), key=lambda p: p.id
        ):
            if plant.added_at >= end_at or (
                plant.archived_at is not None and plant.archived_at < end_at
            ):
                continue
            history = sorted(
                (h for h in await health.status_history(plant.id) if h.old_status and h.new_status),
                key=lambda h: (h.happened_at, h.id),
            )
            a, b = status_at(plant, history, start_at), status_at(plant, history, end_at)
            symptom = any(
                inside(s.observed_at)
                for s in await health.symptoms(plant.id, since=start_at, include_closed=True)
            )
            sign = any(
                inside(g.happened_at) for g in await health.growth(plant.id, since=start_at)
            ) or any(
                c.outcome is ComparisonOutcome.better and inside(c.recorded_at)
                for c in await health.photo_comparisons(plant.id)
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
                    plant_id=plant.id,
                    name=plant.nickname,
                    trend=trend,
                    status_start=a,
                    status_end=b,
                    declining_two_months=trend is ReportTrend.declining
                    and plant.id in declined_before,
                )
            )
            changes += [
                ReportStatusChange(
                    plant_id=plant.id,
                    old_status=h.old_status,
                    new_status=h.new_status,
                    happened_at=h.happened_at,
                )
                for h in history
                if inside(h.happened_at) and h.old_status and h.new_status
            ]
        changes.sort(key=lambda c: (c.happened_at, c.plant_id))
        risks = await self.s.risk_history()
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
        on_time, late = 0, 0
        last = date.fromordinal(nxt.toordinal() - 1)
        for occ in await self.d.tasks.resolved_between(first, last):
            if occ.state is TaskState.done and occ.resolved_at is not None:
                if await self.d.local(occ.resolved_at) <= occ.original_latest_on:
                    on_time += 1
                else:
                    late += 1
        skipped = 0
        for occ in await self.d.tasks.with_latest_between(first, last):
            closed_in_time = occ.resolved_at is not None and occ.resolved_at < end_at
            by_system = occ.state is TaskState.superseded or (
                occ.state is TaskState.cancelled and occ.cancelled_by is None
            )
            # at the end of the month: not done, and not cancelled or superseded by the system
            if not (closed_in_time and (occ.state is TaskState.done or by_system)):
                skipped += 1
        counts = trend_counts(plants)
        report = MonthlyReport(
            month=month,
            built_at=self.d.now(),
            plants=tuple(plants),
            status_changes=tuple(changes),
            risks_opened=opened,
            risks_closed=closed,
            done_on_time=on_time,
            done_late=late,
            skipped=skipped,
            headline=headline(EN, month, counts),  # stored in English, for old rows
        )
        async with self.d.c.db.transaction() as session:
            state = self.d.c.state_for(PACKAGE)
            if await state.set_if_absent(
                session, f"report:{month}", report.model_dump(mode="json")
            ):
                # purge_plant edits the report's lines, never these figures (care-advisor.md 2.2 rule 11)
                await state.set(session, f"report_counts:{month}", cast(JsonValue, counts))
                await self.d.emit(session, ev.HealthReportBuiltEvent, month=month)
                return report
        return await self._stored(month) or report

    async def latest(self, lang: Language = EN) -> MonthlyReport | None:
        keys = sorted(await self.d.slist("report:"))
        stored = await self._stored(keys[-1].removeprefix("report:")) if keys else None
        if stored is None:
            return None
        kept = await self.d.sget(f"report_counts:{stored.month}")
        # a report built before the counts were kept falls back to its plant lines
        counts = (
            cast(Mapping[str, int], kept) if isinstance(kept, dict) else trend_counts(stored.plants)
        )
        return stored.model_copy(update={"headline": headline(lang, stored.month, counts)})

    async def ready(self, lang: Language = EN) -> ReportNotice | None:
        latest = await self.latest()
        if latest is None or await self.d.sget(f"report_announced:{latest.month}") is not None:
            return None
        return ReportNotice(month=latest.month, line=CARE.t(lang, "report.notice"))

    async def announce(self, month: str) -> None:
        if await self._stored(month) is None:
            raise NotFound("report", month)
        if await self.d.sget(f"report_announced:{month}") is None:
            await self.d.sset(f"report_announced:{month}", {"at": self.d.now().isoformat()})

    async def unseen(self, member_id: MemberId) -> bool:
        await self.d.users.member(member_id)
        latest = await self.latest()
        return (
            latest is not None
            and await self.d.sget(f"report_seen:{latest.month}:{member_id}") is None
        )

    async def seen(self, member_id: MemberId) -> None:
        await self.d.users.member(member_id)
        latest = await self.latest()
        if (
            latest is not None
            and await self.d.sget(f"report_seen:{latest.month}:{member_id}") is None
        ):
            await self.d.sset(
                f"report_seen:{latest.month}:{member_id}", {"at": self.d.now().isoformat()}
            )

    async def purge_plant(self, plant_id: PlantId) -> None:
        """Remove the plant's lines from stored reports; the totals stay as they were."""
        for key, raw in (await self.d.slist("report:")).items():
            data: dict[str, Any] = dict(raw)  # type: ignore[arg-type]
            for field in ("plants", "status_changes", "risks_opened", "risks_closed"):
                data[field] = [row for row in data[field] if row["plant_id"] != plant_id]
            if data != raw:
                await self.d.sset(key, data)
