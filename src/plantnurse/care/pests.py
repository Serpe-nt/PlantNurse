"""Pest protocols, the pest watch of a new plant and neighbour inspections (care-advisor.md section 7)."""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from typing import Any

from plantnurse.care import constants as k
from plantnurse.care.copy import CARE
from plantnurse.care.deps import Deps
from plantnurse.care.store import Protocol, Store
from plantnurse.care.wording import EN, date_text
from plantnurse.db.models.care import CareProtocolRow
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import PestProtocolView
from plantnurse.domain.enums import (
    CheckResult,
    HeightPreset,
    Language,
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
from plantnurse.domain.ids import DiagnosisId, OccurrenceId, PlantId, ProtocolId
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


def json_copy(value: Any) -> Any:
    return json.loads(json.dumps(value))


def _kind_of(name: str) -> TaskKind:
    if name == "isolate":
        return TaskKind.isolate
    if name == "traps":
        return TaskKind.set_traps
    return TaskKind.pest_treatment if name.startswith("round:") else TaskKind.pest_inspection


def _signature(occ: Occurrence) -> str:
    """Changes when an occurrence is answered again after an undo."""
    return f"{occ.resolved_record}|{occ.resolved_at}|{occ.response}"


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

    async def view(self, plant_id: PlantId, lang: Language = EN) -> PestProtocolView | None:
        p = await self.active(plant_id)
        if p is None or p.pest_type is None:
            return None
        data = p.data
        name = CARE.t(lang, f"pest.{p.pest_type.value}")
        phase = PestPhase(data["phase"])
        due = date.fromisoformat(data["next_due_on"]) if data.get("next_due_on") else None
        done, total, clean = (
            int(data["rounds_done"]),
            int(data["rounds_total"]),
            len(data["clean_done"]),
        )
        if p.pest_type is PestType.fungus_gnats and phase is PestPhase.traps:
            text = CARE.t(lang, "pest.traps", name=name)
        elif phase is PestPhase.inspections:
            text = CARE.t(
                lang,
                "pest.inspections",
                name=name,
                clean=clean,
                total=len(k.CLEAN_INSPECTION_DAYS),
            )
        elif due:
            text = CARE.t(
                lang,
                "pest.round_due",
                name=name,
                n=done + 1,
                total=total,
                date=date_text(lang, due),
            )
        else:
            text = CARE.t(lang, "pest.round", name=name, n=done + 1, total=total)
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
            same = diagnosis_id is not None and proto.source_diagnosis_id == diagnosis_id
            if proto.data.get("occ") and not same:
                return None
            # a protocol whose first write failed has no occurrence: any retry finishes it
        elif diagnosis_id is not None and any(
            p.source_diagnosis_id == diagnosis_id
            for p in await self.s.protocols(plant_id=plant.id, kind=ProtocolKind.pest)
        ):
            return None  # the diagnosis was acted on once; a repeat after the protocol ended adds nothing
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
        await self._series(
            proto,
            plant,
            today,
            first=int(proto.data["series"]) == 1,
            keep_due=proto.data.get("next_due_on") is not None,
        )
        return proto

    @staticmethod
    def _gen(proto: Protocol) -> str:
        """Key suffix after an undo cancelled occurrences: the same key would hand back the cancelled one."""
        gen = int(proto.data.get("gen", 0))
        return f":u{gen}" if gen else ""

    def _key(self, proto: Protocol, tail: str) -> str:
        return f"care:pest:{proto.id}:{proto.data['series']}:{tail}{self._gen(proto)}"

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

    async def _series(
        self, proto: Protocol, plant: Plant, today: date, *, first: bool, keep_due: bool = False
    ) -> None:
        pest = proto.pest_type or PestType.other
        if first:
            await self._make(proto, plant.id, TaskKind.isolate, today, "isolate")
        if pest is PestType.fungus_gnats:
            await self._make(proto, plant.id, TaskKind.set_traps, today, "traps")
        else:
            await self._make(proto, plant.id, TaskKind.pest_treatment, today, "round:1")
        if not keep_due:  # a repeat must not move the due date of a running protocol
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
            # An undo can reopen the very answer that ended a protocol.
            for proto in await self.s.protocols(state=ProtocolState.completed):
                if proto.kind in (ProtocolKind.pest, ProtocolKind.pest_watch) and (
                    "ended_by" in proto.data
                ):
                    await self._reopen_ended(proto)

    async def _reopen_ended(self, proto: Protocol) -> None:
        """A completed protocol whose ending answer was undone (or answered again) becomes active again."""
        data = proto.data
        oid = int(data["ended_by"])
        occ = await self.d.tasks.get(OccurrenceId(oid))
        sig = _signature(occ)
        if not (
            occ.state in OPEN
            or (occ.state is TaskState.done and data.get("seen", {}).get(str(oid), sig) != sig)
        ):
            return
        started = data.get("started", {}).get(str(oid))  # a watch finding started a protocol
        blocked = (
            proto.kind is ProtocolKind.pest and await self.active(proto.plant_id) is not None
        ) or (started is not None and not await self._remove_started(ProtocolId(started)))
        del data["ended_by"]
        if blocked:  # something moved on since: the ending stands
            await self.s.save(proto)
            return
        async with self.d.c.db.transaction() as s:
            row = await s.get(CareProtocolRow, proto.id)
            if row is None or row.state is not ProtocolState.completed:
                return
            row.state = ProtocolState.active
            row.ended_at = None
            row.data = data
            await self.d.emit(
                s,
                ev.CareProtocolStartedEvent,
                protocol_id=row.id,
                plant_id=row.plant_id,
                kind=row.kind,
                pest_type=row.pest_type,
            )
        proto.state = ProtocolState.active
        await self._sync(proto)  # unhandles the answer

    async def _sync(self, proto: Protocol) -> None:
        handled: list[int] = proto.data.setdefault("handled", [])
        seen: dict[str, str] = proto.data.setdefault(
            "seen", {}
        )  # how each handled answer was resolved
        for _ in range(
            12
        ):  # an answer can create the next occurrence, which may be answered already
            moved = False
            for name, oid in sorted(proto.data.get("occ", {}).items(), key=lambda kv: kv[1]):
                occ = await self.d.tasks.get(OccurrenceId(oid))
                sig = _signature(occ)
                if oid in handled:
                    # Undo reopened it (open now), or reopened and answered again (resolved differently).
                    if occ.state in OPEN or (
                        occ.state is TaskState.done and seen.setdefault(str(oid), sig) != sig
                    ):
                        await self._unhandle(proto, name, occ)
                        moved = True
                    if oid in handled:
                        continue
                if occ.state is not TaskState.done:
                    continue
                handled.append(oid)
                seen[str(oid)] = sig
                moved = True
                found = await self._found(occ)
                if name.startswith("neighbour:"):
                    if found:
                        await self._neighbour_found(proto, occ.plant_id, proto.plant_id, occ)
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

    async def _unhandle(self, proto: Protocol, name: str, occ: Occurrence) -> None:
        """Take back what an answer did once undo reopened it (care-rules 9.3): counts, rounds, successors."""
        data = proto.data
        data["handled"].remove(occ.id)
        data.get("seen", {}).pop(str(occ.id), None)
        successors: list[str] = []
        if name.startswith("neighbour:"):
            started = data.get("started", {}).pop(str(occ.id), None)
            if started is not None:
                await self._remove_started(ProtocolId(started))
        elif proto.kind is ProtocolKind.pest_watch:
            started = data.get("started", {}).pop(str(occ.id), None)
            if started is not None:
                await self._remove_started(ProtocolId(started))
            n = int(name)
            data["clean_done"] = [c for c in data["clean_done"] if c != n]
            successors = [str(n + 1)] if n < len(k.PEST_WATCH_DAYS) else []
        elif name.startswith("clean:"):
            data["clean_done"] = [c for c in data["clean_done"] if c != int(name.split(":")[1])]
            snap = data.get("restarts", {}).pop(str(occ.id), None)
            if snap is not None:
                await self._undo_restart(proto, snap)
        elif name == "traps" or name.startswith("round:"):
            rounds = k.PEST_SERIES[proto.pest_type or PestType.other][0]
            n = 1 if name == "traps" else int(name.split(":")[1])
            successors = (
                [f"round:{n + 1}"]
                if rounds and n < rounds
                else [f"clean:{i}" for i in range(1, len(k.CLEAN_INSPECTION_DAYS) + 1)]
            )
            data["rounds_done"] = min(int(data["rounds_done"]), n - 1)
            data["phase"] = (
                PestPhase.traps if proto.pest_type is PestType.fungus_gnats else PestPhase.rounds
            ).value
            data["next_due_on"] = occ.due_on.isoformat()
        for succ in successors:
            oid = data["occ"].get(succ)
            if oid is None:
                continue
            nxt = await self.d.tasks.get(OccurrenceId(oid))
            if nxt.state in OPEN:
                await self.d.tasks.cancel(SYSTEM, nxt.id, reason="undone")
                del data["occ"][succ]
                data["gen"] = int(data.get("gen", 0)) + 1  # a redo makes a fresh occurrence
        await self.s.save(proto)

    async def _answered(self, oids: Iterable[int]) -> bool:
        for oid in oids:
            if (await self.d.tasks.get(OccurrenceId(oid))).state is TaskState.done:
                return True
        return False

    async def _cancel_undone(self, oids: Iterable[int]) -> None:
        for oid in oids:
            occ = await self.d.tasks.get(OccurrenceId(oid))
            if occ.state in OPEN:
                await self.d.tasks.cancel(SYSTEM, occ.id, reason="undone")

    async def _remove_started(self, protocol_id: ProtocolId) -> bool:
        """Take back the protocol a finding started; False when something was answered in it (it stays)."""
        started = await self.s.protocol(protocol_id)
        if started is None or started.state is not ProtocolState.active:
            return True
        oids = list(started.data.get("occ", {}).values())
        if await self._answered(oids):
            return False
        await self._cancel_undone(oids)
        await self.s.end(started, ProtocolState.cancelled)  # care_protocols rows are never deleted
        return True

    async def _undo_restart(self, proto: Protocol, snap: dict[str, Any]) -> None:
        """An own finding undone: back to the series before it, unless the new series has an answer."""
        data = proto.data
        before = set(snap["occ"].values())
        fresh = [
            oid
            for name, oid in data["occ"].items()
            if not name.startswith("neighbour:") and oid not in before
        ]
        if await self._answered(fresh):
            return
        await self._cancel_undone(fresh)
        data["occ"] = snap["occ"] | {
            name: oid for name, oid in data["occ"].items() if name.startswith("neighbour:")
        }
        for key in ("series", "rounds_done", "clean_done", "phase", "next_due_on"):
            data[key] = snap[key]
        data["gen"] = int(data.get("gen", 0)) + 1  # superseded ones cannot reopen: make them again
        plant_id = proto.plant_id
        for name, due in snap["superseded"].items():
            await self._make(proto, plant_id, _kind_of(name), date.fromisoformat(due), name)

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
                await self._restart(proto, occ)
                return
            n = int(name.split(":")[1])
            if n not in data["clean_done"]:
                data["clean_done"] = sorted({*data["clean_done"], n})
            if len(data["clean_done"]) >= len(k.CLEAN_INSPECTION_DAYS):
                data["ended_by"] = occ.id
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

    async def _restart(self, proto: Protocol, found_at: Occurrence) -> None:
        """A finding at an own inspection: supersede the open own occurrences, round 1 (or traps) today."""
        data = proto.data
        superseded: dict[str, str] = {}
        # What an undo of this finding restores (see _undo_restart).
        data.setdefault("restarts", {})[str(found_at.id)] = {
            key: json_copy(data[key])
            for key in ("series", "rounds_done", "clean_done", "phase", "next_due_on", "occ")
        } | {"superseded": superseded}
        for name, oid in list(data["occ"].items()):
            if name.startswith("neighbour:"):
                continue
            occ = await self.d.tasks.get(OccurrenceId(oid))
            if occ.state in OPEN:
                await self.d.tasks.supersede(SYSTEM, occ.id)
                superseded[name] = occ.due_on.isoformat()
        data["series"] = int(data["series"]) + 1
        data["rounds_done"] = 0
        data["clean_done"] = []
        data["phase"] = (
            PestPhase.traps if proto.pest_type is PestType.fungus_gnats else PestPhase.rounds
        ).value
        plant = await self.d.inventory.plant(proto.plant_id)
        await self._series(proto, plant, await self.d.today(), first=False)

    async def _neighbour_found(
        self, source: Protocol, plant_id: PlantId, source_id: PlantId, occ: Occurrence
    ) -> None:
        sources = await self.s.protocols(plant_id=source_id, kind=ProtocolKind.pest)
        pest = sources[-1].pest_type if sources and sources[-1].pest_type else PestType.other
        plant = await self.d.inventory.plant(plant_id)
        started = await self.start(plant, pest)
        if started is not None:  # remembered so an undo can take it back; the caller saves
            source.data.setdefault("started", {})[str(occ.id)] = started.id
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
                active.data["date_cleared"] = True  # unlike a watch ended by the risk or an archive
                await self.s.end(active, ProtocolState.cancelled)
            return None
        if active is None:
            if any(
                not w.data.get("date_cleared") for w in watches
            ) or await self.d.today() > on + timedelta(days=k.NEW_TO_HOME_DAYS):
                return None
            active = await self.s.start_protocol(
                plant.id, ProtocolKind.pest_watch, {"occ": {}, "clean_done": []}
            )
        if await self.d.today() > on + timedelta(days=k.NEW_TO_HOME_DAYS):
            # past the window: a check kept open through its due day (end_watch) ends with the watch now
            await self.end_watch(plant.id)
            return None
        first = await self._watch_check(active, plant.id, on, 1)
        for name in sorted(int(n) for n in active.data["occ"] if n.isdigit() and int(n) > 1):
            await self._watch_check(
                active, plant.id, on, name
            )  # a corrected date moves every open check
        return first

    async def _watch_check(
        self, proto: Protocol, plant_id: PlantId, on: date, index: int
    ) -> OccurrenceId:
        due = on + timedelta(days=k.PEST_WATCH_DAYS[index - 1])
        occ = await self.d.occurrence(
            plant_id,
            TaskKind.pest_check,
            TaskOrigin.pest_protocol,
            due,
            f"care:pest_watch:{proto.id}:{index}{self._gen(proto)}",
            source_ref=f"protocol:{proto.id}",
        )
        if (
            occ.state in OPEN and occ.due_on != due
        ):  # the date was corrected: the key stays, the day moves
            window = await self.d.engine.window_for(
                TaskKind.pest_check, TaskOrigin.pest_protocol, plant_id, due
            )
            occ = await self.d.tasks.redate(
                SYSTEM,
                occ.id,
                due_on=due,
                earliest_on=window.earliest_on,
                latest_on=window.latest_on,
            )
        proto.data["occ"][str(index)] = occ.id
        await self.s.save(proto)
        return OccurrenceId(occ.id)

    async def _watch_answer(self, proto: Protocol, name: str, found: bool) -> None:
        plant = await self.d.inventory.plant(proto.plant_id)
        oid = proto.data["occ"][name]
        if found:
            await self._cancel_open(proto)
            # Start before ending: if start fails the answer is not saved as handled, so the next sync retries.
            started = await self.start(plant, PestType.other)
            if started is not None:  # remembered so an undo can take it back
                proto.data.setdefault("started", {})[str(oid)] = started.id
            proto.data["ended_by"] = oid
            await self.s.end(proto, ProtocolState.completed)
            return
        clean = sorted({*proto.data["clean_done"], int(name)})
        proto.data["clean_done"] = clean
        if len(clean) >= len(k.PEST_WATCH_DAYS):
            proto.data["ended_by"] = oid
            await self.s.end(proto, ProtocolState.completed)
            return
        on = plant.new_to_home_on or await self.d.today()
        await self._watch_check(proto, plant.id, on, int(name) + 1)

    async def _cancel_open(self, proto: Protocol, keep_due: date | None = None) -> bool:
        """Cancel the protocol's open occurrences, except one due on `keep_due`; True when one was kept."""
        kept = False
        for oid in list(proto.data.get("occ", {}).values()):
            occ = await self.d.tasks.get(OccurrenceId(oid))
            if occ.state not in OPEN:
                continue
            if occ.due_on == keep_due:
                kept = True
                continue
            await self.d.tasks.cancel(SYSTEM, occ.id, reason="protocol_ended")
        return kept

    async def end_watch(self, plant_id: PlantId) -> None:
        """The new_to_home risk closed: the watch ends cancelled and its open inspection with it.

        The risk closes on the day the second inspection is due (date + 14); that inspection stays open
        through its due day so the household can still answer it, and the daily job ends the watch after.
        """
        cleared = (await self.d.inventory.plant(plant_id)).new_to_home_on is None
        today = await self.d.today()
        for watch in await self.s.protocols(
            plant_id=plant_id, kind=ProtocolKind.pest_watch, state=ProtocolState.active
        ):
            if await self._cancel_open(watch, None if cleared else today):
                continue
            if cleared:
                watch.data["date_cleared"] = (
                    True  # the date can be set again; a lapsed or closed watch stays ended
                )
            await self.s.end(watch, ProtocolState.cancelled)

    async def on_archived(self, plant_id: PlantId) -> None:
        """Active protocols of an archived plant end as cancelled; archive already cancelled their occurrences."""
        for proto in await self.s.protocols(plant_id=plant_id, state=ProtocolState.active):
            if proto.kind in (ProtocolKind.pest, ProtocolKind.pest_watch):
                await self.s.end(proto, ProtocolState.cancelled)
