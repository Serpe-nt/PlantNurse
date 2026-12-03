"""The re-evaluation queue (engine.md section 3 rule 8): one queued run per plant, at most one start
per 30 minutes. It lives in package_state, key `reeval:<plant_id>`."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.domain.ids import PlantId
from plantnurse.engine.constants import PACKAGE, REEVAL_KEY_PREFIX


def _at(value: Any) -> datetime | None:
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class ReevalQueue:
    def __init__(self, container: Container) -> None:
        self._c = container
        self._state = container.state_for(PACKAGE)

    @staticmethod
    def key(plant_id: PlantId | int) -> str:
        return f"{REEVAL_KEY_PREFIX}{int(plant_id)}"

    async def _read(
        self, session: Any, plant_id: PlantId | int
    ) -> tuple[datetime | None, datetime | None]:
        value = await self._state.get(session, self.key(plant_id))
        if not isinstance(value, dict):
            return None, None
        return _at(value.get("run_at")), _at(value.get("last_started_at"))

    async def _write(
        self,
        session: Any,
        plant_id: PlantId | int,
        run_at: datetime | None,
        started: datetime | None,
    ) -> None:
        await self._state.set(
            session,
            self.key(plant_id),
            {"run_at": _iso(run_at), "last_started_at": _iso(started)},
        )

    async def queue(self, plant_id: PlantId, now: datetime) -> None:
        """Queue one run: at once when none started in the last 30 minutes, else 30 minutes after
        the last start. A plant already queued stays queued once, however many changes arrive."""
        async with self._c.db.transaction() as session:
            run_at, started = await self._read(session, plant_id)
            if run_at is not None:
                return
            soonest = started + DEFAULTS.reevaluation_collapse if started is not None else now
            await self._write(session, plant_id, max(now, soonest), started)

    async def claim(self, plant_id: PlantId, now: datetime) -> bool:
        """Take a queued run that is due: True exactly once per queued run."""
        async with self._c.db.transaction() as session:
            run_at, _ = await self._read(session, plant_id)
            if run_at is None or run_at > now:
                return False
            await self._write(session, plant_id, None, now)
            return True

    async def mark_started(self, plant_id: PlantId, now: datetime) -> None:
        """A morning or on-demand evaluation started: the 30-minute window counts from here."""
        async with self._c.db.transaction() as session:
            run_at, _ = await self._read(session, plant_id)
            await self._write(session, plant_id, run_at, now)

    async def queued(self) -> dict[PlantId, datetime]:
        rows = await self._state.list(REEVAL_KEY_PREFIX)
        out: dict[PlantId, datetime] = {}
        for key, value in rows.items():
            run_at = _at(value.get("run_at")) if isinstance(value, dict) else None
            if run_at is not None:
                out[PlantId(int(key.removeprefix(REEVAL_KEY_PREFIX)))] = run_at
        return out

    async def forget(self, plant_id: PlantId) -> None:
        async with self._c.db.transaction() as session:
            await self._state.delete(session, self.key(plant_id))
