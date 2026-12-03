# ruff: noqa: RUF001  (the normative strings of care-advisor.md use en dashes)
"""Pest protocols, the pest watch of a new plant and neighbour inspections (care-advisor.md section 7)."""

from __future__ import annotations

import asyncio
import math
from datetime import date, datetime, timedelta
from typing import Any

from plantnurse.care import constants as k
from plantnurse.care.deps import Deps
from plantnurse.care.store import Protocol, Store
from plantnurse.care.wording import date_text
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import PestProtocolView
from plantnurse.domain.enums import (
    CheckResult,
    HeightPreset,
    PestPhase,
    PestType,
    ProtocolKind,
    ProtocolState,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    TaskState,
    UrgentAlertKind,
)
from plantnurse.domain.ids import DiagnosisId, OccurrenceId, PlantId
from plantnurse.domain.nudges import PestsNearbyPayload
from plantnurse.domain.services import CareEntry, Occurrence, Placement, Plant

OPEN = (TaskState.open, TaskState.snoozed)


def _dist(a: Placement, b: Placement) -> float | None:
    if a.x_m is None or a.y_m is None or b.x_m is None or b.y_m is None:
        return None
    return math.hypot(a.x_m - b.x_m, a.y_m - b.y_m)


def _near(a: Placement, b: Placement, radius: float) -> bool:
    """Same room and within the radius; an unknown position counts as near (care-advisor.md 7 rule 3)."""
    if a.room_id != b.room_id:
        return False
    d = _dist(a, b)
    return d is None or d <= radius


class Pests:
    def __init__(self, deps: Deps, store: Store) -> None:
        self.d = deps
        self.s = store
        self._sync_lock = asyncio.Lock()

    # -- views ---------------------------------------------------------------------------------
    async def active(self, plant_id: PlantId) -> Protocol | None:
        return await self.s.active(plant_id, ProtocolKind.pest)

    async def has_gnats(self, plant_id: PlantId) -> bool:
        proto = await self.active(plant_id)
        return proto is not None and proto.pest_type is PestType.fungus_gnats

    async def view(self, plant_id: PlantId) -> PestProtocolView | None:
        p = await self.active(plant_id)
        if p is None or p.pest_type is None:
            return None
        data = p.data
        name = p.pest_type.value.replace("_", " ").capitalize()
        phase = PestPhase(data["phase"])
        due = date.fromisoformat(data["next_due_on"]) if data.get("next_due_on") else None
        done, total, clean = (
            int(data["rounds_done"]),
            int(data["rounds_total"]),
            len(data["clean_done"]),
        )
        if p.pest_type is PestType.fungus_gnats and phase is PestPhase.traps:
            text = f"{name}: set traps and let the top 2–3 cm dry before watering."
        elif phase is PestPhase.inspections:
            text = f"{name}: treatment done, {clean} of 2 clean inspections. Keep it apart from other plants."
        else:
            text = (
                f"{name}: treatment round {done + 1} of {total}"
                + (f" due {date_text(due)}" if due else "")
                + ". Keep it apart from other plants."
            )
        return PestProtocolView(
            protocol_id=p.id,
            plant_id=plant_id,
            pest_type=p.pest_type,
            started_at=p.started_at,
            phase=phase,
            rounds_total=total,
            rounds_done=done,
            next_due_on=due,
            clean_inspections=clean,
            key=f"pest.{p.pest_type.value}",
            text=text,
        )

    # -- starting ------------------------------------------------------------------------------
    async def start(
        self, plant: Plant, pest: PestType, diagnosis_id: DiagnosisId | None = None
    ) -> Protocol | None:
        """Start a protocol unless one is active; a redelivery of the same diagnosis re-creates what is missing."""
        proto = await self.active(plant.id)
        if proto is not None:
            if diagnosis_id is None or proto.source_diagnosis_id != diagnosis_id:
                return None
        else:
            rounds = k.PEST_SERIES[pest][0]
            proto = await self.s.start_protocol(
                plant.id,
                ProtocolKind.pest,
                {
                    "series": 1,
                    "rounds_total": rounds,
                    "rounds_done": 0,
                    "phase": (
                        PestPhase.traps if pest is PestType.fungus_gnats else PestPhase.rounds
                    ).value,
                    "next_due_on": None,
                    "clean_done": [],
                    "occ": {},
                },
                pest_type=pest,
                diagnosis_id=diagnosis_id,
            )
        today = await self.d.today()
        await self._series(proto, plant, today, first=True)
        return proto

    def _key(self, proto: Protocol, tail: str) -> str:
        return f"care:pest:{proto.id}:{proto.data['series']}:{tail}"

    async def _make(
        self,
        proto: Protocol,
        plant_id: PlantId,
        kind: TaskKind,
        due: date,
        name: str,
        payload: dict[str, Any] | None = None,
    ) -> OccurrenceId:
        occ = await self.d.occurrence(
            plant_id,
            kind,
            TaskOrigin.pest_protocol,
            due,
            self._key(proto, name),
            source_ref=f"protocol:{proto.id}",
            payload=payload,
        )
        proto.data["occ"][name] = occ.id
        return occ.id

    async def _series(self, proto: Protocol, plant: Plant, today: date, *, first: bool) -> None:
        pest = proto.pest_type or PestType.other
        if first:
            await self._make(proto, plant.id, TaskKind.isolate, today, "isolate")
        if pest is PestType.fungus_gnats:
            await self._make(proto, plant.id, TaskKind.set_traps, today, "traps")
        else:
            await self._make(proto, plant.id, TaskKind.pest_treatment, today, "round:1")
        proto.data["next_due_on"] = today.isoformat()
        if first:
            for other in await self.neighbours(plant):
                await self._make(
                    proto,
                    other,
                    TaskKind.pest_inspection,
                    today,
                    f"neighbour:{other}",
                    {"source_plant_id": plant.id},
                )
        await self.s.save(proto)

    # -- neighbours ----------------------------------------------------------------------------
    async def neighbours(self, plant: Plant) -> list[PlantId]:
        inv = self.d.inventory
        found: set[PlantId] = set()
        current = plant.placement
        if current is not None:
            for other in await inv.plants_in_room(current.room_id):
                if other.id == plant.id or other.archived_at is not None or other.placement is None:
                    continue
                shelf = (
                    current.height_preset is HeightPreset.shelf
                    and other.placement.height_preset is HeightPreset.shelf
                )
                if _near(current, other.placement, k.NEIGHBOUR_RADIUS_M) or (
                    shelf and _near(current, other.placement, k.SHELF_RADIUS_M)
                ):
                    found.add(other.id)
        now = self.d.now()
        since = now - k.NEIGHBOUR_LOOKBACK
        mine = await inv.placements(plant.id, since=since)
        spans = [
            (p, p.effective_from, mine[i + 1].effective_from if i + 1 < len(mine) else now)
            for i, p in enumerate(mine)
        ]
        rooms = {p.room_id for p in mine}
        candidates: set[PlantId] = set()
        for room_id in rooms:
            for q in await inv.room_placements(room_id, since=since):
                candidates.add(q.plant_id)
        candidates.discard(plant.id)
        for cid in sorted(candidates - found):
            other = await inv.plant(cid)
            if other.archived_at is not None:
                continue
            theirs = await inv.placements(cid, since=since)
            for i, q in enumerate(theirs):
                q_end = theirs[i + 1].effective_from if i + 1 < len(theirs) else now
                if any(
                    _near(p, q, k.NEIGHBOUR_RADIUS_M)
                    and max(p_from, q.effective_from, since) < min(p_to, q_end)
                    for p, p_from, p_to in spans
                ):
                    found.add(cid)
                    break
        return sorted(found)

    # -- resolution ----------------------------------------------------------------------------
    async def sync(self) -> None:
        """Advance every active protocol from the state of its occurrences.

        Tasks resolves some occurrences as a side effect of logged care (a pest check also resolves the
        plant's other open pest checks) and says so in no occurrence event, so this reads the occurrences
        themselves. Each answer is handled once (`handled`); running it twice changes nothing.
        """
        async with self._sync_lock:
            for proto in await self.s.protocols(state=ProtocolState.active):
                if proto.kind in (ProtocolKind.pest, ProtocolKind.pest_watch):
                    await self._sync(proto)

    async def _sync(self, proto: Protocol) -> None:
        handled: list[int] = proto.data.setdefault("handled", [])
        for _ in range(
            12
        ):  # an answer can create the next occurrence, which may be answered already
            moved = False
            for name, oid in sorted(proto.data.get("occ", {}).items(), key=lambda kv: kv[1]):
                if oid in handled:
                    continue
                occ = await self.d.tasks.get(OccurrenceId(oid))
                if occ.state is not TaskState.done:
                    continue
                handled.append(oid)
                moved = True
                found = await self._found(occ)
                if name.startswith("neighbour:"):
                    if found:
                        await self._neighbour_found(occ.plant_id, proto.plant_id, occ)
                    await self.s.save(proto)
                elif proto.kind is ProtocolKind.pest_watch:
                    await self._watch_answer(proto, name, found)
                else:
                    await self._own_resolved(proto, name, occ, found)
                fresh = await self.s.protocol(proto.id)
                if fresh is None or fresh.state is not ProtocolState.active:
                    return
            if not moved:
                return

    async def _entry(self, occ: Occurrence) -> CareEntry | None:
        ref = occ.resolved_record or ""
        if not ref.startswith("care:"):
            return None
        for entry in await self.d.care.entries(occ.plant_id, limit=200):
            if entry.id == int(ref.split(":")[1]):
                return entry
        return None

    async def _found(self, occ: Occurrence) -> bool:
        """The answer of a done pest check: its own response, else what the care entry that resolved it says."""
        if occ.response is not None:
            return occ.response is TaskResponse.found_something
        entry = await self._entry(occ)
        return entry is not None and entry.check_result is CheckResult.found_something

    async def _happened_on(self, occ: Occurrence) -> date:
        entry = await self._entry(occ)
        at: datetime = entry.happened_at if entry else occ.resolved_at or self.d.now()
        return await self.d.local(at)

    async def _own_resolved(self, proto: Protocol, name: str, occ: Occurrence, found: bool) -> None:
        data = proto.data
        plant_id = proto.plant_id
        pest = proto.pest_type or PestType.other
        rounds, lower, _ = k.PEST_SERIES[pest]
        if name.startswith("clean:"):
            if found:
                await self._restart(proto)
                return
            n = int(name.split(":")[1])
            if n not in data["clean_done"]:
                data["clean_done"] = sorted({*data["clean_done"], n})
            if len(data["clean_done"]) >= len(k.CLEAN_INSPECTION_DAYS):
                await self.s.end(proto, ProtocolState.completed)
            else:
                await self.s.save(proto)
            return
        if name == "traps" or name.startswith("round:"):
            n = 1 if name == "traps" else int(name.split(":")[1])
            done_on = await self._happened_on(occ)
            data["rounds_done"] = max(int(data["rounds_done"]), n if rounds else 0)
            if rounds and n < rounds:
                due = done_on + timedelta(days=lower)
                await self._make(proto, plant_id, TaskKind.pest_treatment, due, f"round:{n + 1}")
                data["next_due_on"] = due.isoformat()
            else:
                data["phase"] = PestPhase.inspections.value
                for i, days in enumerate(k.CLEAN_INSPECTION_DAYS, start=1):
                    await self._make(
                        proto,
                        plant_id,
                        TaskKind.pest_inspection,
                        done_on + timedelta(days=days),
                        f"clean:{i}",
                    )
                data["next_due_on"] = (
                    done_on + timedelta(days=k.CLEAN_INSPECTION_DAYS[0])
                ).isoformat()
            await self.s.save(proto)
        else:
            await self.s.save(proto)  # the isolate answer: keep `handled` honest

    async def _restart(self, proto: Protocol) -> None:
        """A finding at an own inspection: supersede the open own occurrences, round 1 (or traps) today."""
        data = proto.data
        for name, oid in list(data["occ"].items()):
            if name.startswith("neighbour:"):
                continue
            occ = await self.d.tasks.get(OccurrenceId(oid))
            if occ.state in OPEN:
                await self.d.tasks.supersede(SYSTEM, occ.id)
        data["series"] = int(data["series"]) + 1
        data["rounds_done"] = 0
        data["clean_done"] = []
        data["phase"] = (
            PestPhase.traps if proto.pest_type is PestType.fungus_gnats else PestPhase.rounds
        ).value
        plant = await self.d.inventory.plant(proto.plant_id)
        await self._series(proto, plant, await self.d.today(), first=False)

    async def _neighbour_found(
        self, plant_id: PlantId, source_id: PlantId, occ: Occurrence
    ) -> None:
        sources = await self.s.protocols(plant_id=source_id, kind=ProtocolKind.pest)
        pest = sources[-1].pest_type if sources and sources[-1].pest_type else PestType.other
        plant = await self.d.inventory.plant(plant_id)
        await self.start(plant, pest)
        alerts = self.d.alerts
        if alerts is not None:
            await alerts.raise_alert(
                f"pests_nearby:{plant_id}:{source_id}",
                UrgentAlertKind.pests_nearby,
                (plant_id, source_id),
                PestsNearbyPayload(pest_type=pest, source_plant_id=source_id, occurrence_id=occ.id),
            )

    # -- pest watch ----------------------------------------------------------------------------
    async def ensure_watch(self, plant: Plant) -> OccurrenceId | None:
        """A two-inspection watch for a plant new to the home; returns its first inspection.

        The second inspection is made only when the first is answered (Tasks resolves every open pest check
        of a plant when one is logged, so two open ones could not be told apart).
        """
        on = plant.new_to_home_on
        watches = await self.s.protocols(plant_id=plant.id, kind=ProtocolKind.pest_watch)
        active = next((w for w in watches if w.state is ProtocolState.active), None)
        if on is None:
            if active is not None:
                await self._cancel_open(active)
                await self.s.end(active, ProtocolState.cancelled)
            return None
        if active is None:
            if watches or await self.d.today() > on + timedelta(days=k.NEW_TO_HOME_DAYS):
                return None
            active = await self.s.start_protocol(
                plant.id, ProtocolKind.pest_watch, {"occ": {}, "clean_done": []}
            )
        return await self._watch_check(active, plant.id, on, 1)

    async def _watch_check(
        self, proto: Protocol, plant_id: PlantId, on: date, index: int
    ) -> OccurrenceId:
        occ = await self.d.occurrence(
            plant_id,
            TaskKind.pest_check,
            TaskOrigin.pest_protocol,
            on + timedelta(days=k.PEST_WATCH_DAYS[index - 1]),
            f"care:pest_watch:{proto.id}:{index}",
            source_ref=f"protocol:{proto.id}",
        )
        proto.data["occ"][str(index)] = occ.id
        await self.s.save(proto)
        return OccurrenceId(occ.id)

    async def _watch_answer(self, proto: Protocol, name: str, found: bool) -> None:
        plant = await self.d.inventory.plant(proto.plant_id)
        if found:
            await self._cancel_open(proto)
            await self.s.end(proto, ProtocolState.completed)
            await self.start(plant, PestType.other)
            return
        clean = sorted({*proto.data["clean_done"], int(name)})
        proto.data["clean_done"] = clean
        if len(clean) >= len(k.PEST_WATCH_DAYS):
            await self.s.end(proto, ProtocolState.completed)
            return
        on = plant.new_to_home_on or await self.d.today()
        await self._watch_check(proto, plant.id, on, int(name) + 1)

    async def _cancel_open(self, proto: Protocol) -> None:
        for oid in list(proto.data.get("occ", {}).values()):
            occ = await self.d.tasks.get(OccurrenceId(oid))
            if occ.state in OPEN:
                await self.d.tasks.cancel(SYSTEM, occ.id, reason="protocol_ended")

    async def on_archived(self, plant_id: PlantId) -> None:
        """Active protocols of an archived plant end as cancelled; archive already cancelled their occurrences."""
        for proto in await self.s.protocols(plant_id=plant_id, state=ProtocolState.active):
            if proto.kind in (ProtocolKind.pest, ProtocolKind.pest_watch):
                await self.s.end(proto, ProtocolState.cancelled)
