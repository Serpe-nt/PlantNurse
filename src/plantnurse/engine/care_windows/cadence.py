"""Chore cadence (care-rules.md 7.11, engine.md section 1 rule 13), kept in the engine's package_state."""

from __future__ import annotations

from datetime import date

from plantnurse.container import Container
from plantnurse.domain.enums import ChoreCadence, TaskKind
from plantnurse.domain.ids import PlantId
from plantnurse.engine.care_windows import constants as k
from plantnurse.state import JsonValue


def interval_days(kind: TaskKind, cadence: ChoreCadence = ChoreCadence.normal) -> int:
    """The days between two of the plant's chores of this kind."""
    base = k.CHORE_INTERVAL_DAYS[kind]
    return base * k.CADENCE_HALF_FACTOR if cadence is ChoreCadence.half else base


class Cadences:
    """What members chose for a plant's chores, and which cadence questions are pending or asked."""

    def __init__(self, container: Container) -> None:
        self._c = container
        self._state = container.state_for(k.PACKAGE)

    async def _get(self, key: str) -> JsonValue | None:
        async with self._c.db.session() as session:
            return await self._state.get(session, key)

    async def _set(self, key: str, value: JsonValue) -> None:
        async with self._c.db.transaction() as session:
            await self._state.set(session, key, value)

    async def _del(self, key: str) -> None:
        async with self._c.db.transaction() as session:
            await self._state.delete(session, key)

    @staticmethod
    def _tail(plant_id: PlantId, kind: TaskKind) -> str:
        return f"{plant_id}:{kind.value}"

    async def get(self, plant_id: PlantId, kind: TaskKind) -> ChoreCadence:
        raw = await self._get(f"{k.CADENCE_PREFIX}{self._tail(plant_id, kind)}")
        return ChoreCadence(raw) if isinstance(raw, str) else ChoreCadence.normal

    async def all(self, plant_id: PlantId) -> dict[TaskKind, ChoreCadence]:
        prefix = f"{k.CADENCE_PREFIX}{plant_id}:"
        rows = await self._state.list(prefix)
        return {
            TaskKind(key.removeprefix(prefix)): ChoreCadence(value)
            for key, value in rows.items()
            if isinstance(value, str)
        }

    async def set(self, plant_id: PlantId, kind: TaskKind, cadence: ChoreCadence) -> None:
        key = f"{k.CADENCE_PREFIX}{self._tail(plant_id, kind)}"
        if cadence is ChoreCadence.normal:
            await self._del(key)
        else:
            await self._set(key, cadence.value)

    async def asked(self, plant_id: PlantId, kind: TaskKind) -> bool:
        return await self._get(f"{k.CADENCE_ASKED_PREFIX}{self._tail(plant_id, kind)}") is not None

    async def mark_asked(self, plant_id: PlantId, kind: TaskKind) -> None:
        """Carried by a released care message, or answered: never asked again; no longer pending."""
        tail = self._tail(plant_id, kind)
        await self._set(f"{k.CADENCE_ASKED_PREFIX}{tail}", True)
        await self._del(f"{k.CADENCE_PENDING_PREFIX}{tail}")

    async def chosen(self, plant_id: PlantId, kind: TaskKind) -> bool:
        """A member has answered this plant's question for the kind (Keep included): never asked again."""
        return await self._get(f"{k.CADENCE_CHOSEN_PREFIX}{self._tail(plant_id, kind)}") is not None

    async def mark_chosen(self, plant_id: PlantId, kind: TaskKind) -> None:
        """An answer: final, and it clears a question that was waiting to be asked again."""
        await self._set(f"{k.CADENCE_CHOSEN_PREFIX}{self._tail(plant_id, kind)}", True)
        await self.mark_asked(plant_id, kind)

    async def add_pending(self, plant_id: PlantId, kind: TaskKind, since: date) -> None:
        tail = self._tail(plant_id, kind)
        if await self._get(f"{k.CADENCE_PENDING_PREFIX}{tail}") is None:
            await self._set(f"{k.CADENCE_PENDING_PREFIX}{tail}", {"since": since.isoformat()})

    async def pending(self) -> dict[tuple[PlantId, TaskKind], date]:
        out: dict[tuple[PlantId, TaskKind], date] = {}
        for key, value in (await self._state.list(k.CADENCE_PENDING_PREFIX)).items():
            plant, _, kind = key.removeprefix(k.CADENCE_PENDING_PREFIX).partition(":")
            if isinstance(value, dict) and isinstance(value.get("since"), str):
                out[(PlantId(int(plant)), TaskKind(kind))] = date.fromisoformat(str(value["since"]))
        return out

    async def lapse_since(self) -> date | None:
        """The cut-over day of the lapse rule, None before the first planning applied it."""
        raw = await self._get(k.LAPSE_SINCE_KEY)
        if isinstance(raw, dict) and isinstance(raw.get("local_date"), str):
            return date.fromisoformat(str(raw["local_date"]))
        return None

    async def ensure_lapse_since(self, today: date) -> date:
        """Write the cut-over day at the first planning that applies the rule; every later call reads it."""
        found = await self.lapse_since()
        if found is not None:
            return found
        await self._set(k.LAPSE_SINCE_KEY, {"local_date": today.isoformat()})
        return today

    async def next_resume(self, plant_id: PlantId, kind: TaskKind) -> int:
        """1, 2, 3 ... for each time a stopped chore is resumed: part of its idempotency key."""
        async with self._c.db.transaction() as session:
            return await self._state.increment(
                session, f"{k.CADENCE_RESUME_PREFIX}{self._tail(plant_id, kind)}"
            )

    async def purge(self, plant_id: PlantId) -> None:
        for prefix in (
            k.CADENCE_PREFIX,
            k.CADENCE_ASKED_PREFIX,
            k.CADENCE_PENDING_PREFIX,
            k.CADENCE_CHOSEN_PREFIX,
            k.CADENCE_RESUME_PREFIX,
        ):
            for key in await self._state.list(f"{prefix}{plant_id}:"):
                await self._del(key)
