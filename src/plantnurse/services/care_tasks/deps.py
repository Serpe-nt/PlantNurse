"""What the care and tasks services share: the unit of work, the household zone and the engine seams."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from plantnurse.clock import local_date
from plantnurse.domain.engine import CareGuard, Engine
from plantnurse.domain.services import Household
from plantnurse.services.common.uow import UnitOfWork
from plantnurse.state import StateHandle


@dataclass(frozen=True)
class Deps:
    """`guard` and `engine` are looked up at call time: services register before the engine."""

    uow: UnitOfWork
    household: Household
    guard: Callable[[], CareGuard]
    engine: Callable[[], Engine]
    state: StateHandle  # package_state, namespace `observations.PACKAGE`

    def now(self) -> datetime:
        return self.uow.clock.now()

    async def zone(self) -> ZoneInfo:
        return ZoneInfo(await self.household.time_zone())

    async def today(self) -> date:
        return local_date(self.now(), await self.zone())
