"""The household's clock rules for nudges (nudges.md section 2): local times, quiet hours, cut-off."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from plantnurse.clock import local_date, local_to_utc
from plantnurse.container import Container
from plantnurse.domain.services import Household, HouseholdSettings
from plantnurse.engine.nudge_planning import constants as k

logger = logging.getLogger(__name__)


def in_quiet_time(clock_time: time, start: time, end: time) -> bool:
    """start <= t < end, or across midnight when start > end; start == end means no quiet hours."""
    if start == end:
        return False
    if start < end:
        return start <= clock_time < end
    return clock_time >= start or clock_time < end


@dataclass(frozen=True)
class Rules:
    """One reading of the household settings and zone; build it once per operation."""

    zone: ZoneInfo
    settings: HouseholdSettings

    def local(self, day: date, at: time) -> datetime:
        return local_to_utc(day, at, self.zone)

    def date_of(self, instant: datetime) -> date:
        return local_date(instant, self.zone)

    def in_quiet(self, instant: datetime) -> bool:
        s = self.settings
        return in_quiet_time(
            instant.astimezone(self.zone).time(), s.quiet_hours_start, s.quiet_hours_end
        )

    def next_morning(self, instant: datetime) -> datetime:
        """The first instant after `instant` whose local clock time is the end of quiet hours."""
        day = self.date_of(instant)
        candidate = self.local(day, self.settings.quiet_hours_end)
        if candidate <= instant:
            # The wall time may repeat (clocks fall back): its second occurrence can still be ahead.
            end = self.settings.quiet_hours_end
            second = datetime.combine(day, end).replace(tzinfo=self.zone, fold=1).astimezone(UTC)
            if second > instant and second.astimezone(self.zone).time() == end:
                return second
            candidate = self.local(day + timedelta(days=1), end)
        return candidate

    def quiet_end_after(self, instant: datetime) -> datetime:
        return self.next_morning(instant) if self.in_quiet(instant) else instant

    def cutoff(self, day: date) -> datetime:
        return self.local(day, self.settings.routine_cutoff_time)

    def care_round(self, day: date) -> datetime:
        """The care-round instant; a stored time inside quiet hours is replaced by their end."""
        s = self.settings
        at = s.care_round_time
        if in_quiet_time(at, s.quiet_hours_start, s.quiet_hours_end):
            logger.warning(k.CARE_ROUND_IN_QUIET)
            at = s.quiet_hours_end
        return self.local(day, at)

    def evening(self, day: date) -> datetime:
        return self.local(day, self.settings.evening_reminder_time)


async def load_rules(container: Container) -> Rules:
    household = container.get(Household)
    return Rules(ZoneInfo(await household.time_zone()), await household.settings())
