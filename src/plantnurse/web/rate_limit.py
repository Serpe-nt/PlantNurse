"""In-process sliding-window limits (web-api.md section 6). A restart resets them."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from datetime import datetime, timedelta

from plantnurse.config import DEFAULTS
from plantnurse.web.constants import FAILED_AUTH_WINDOW, RATE_WINDOW


class RateLimited(Exception):
    """A 429. `retry_after_s` is whole seconds, at least 1."""

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(f"rate limited: retry after {retry_after_s}s")
        self.retry_after_s = retry_after_s


def _retry_after(oldest: datetime, window: timedelta, now: datetime) -> int:
    return max(1, math.ceil((oldest + window - now).total_seconds()))


def _prune(hits: deque[datetime], window: timedelta, now: datetime) -> None:
    while hits and hits[0] <= now - window:  # the window is (now - window, now]
        hits.popleft()


class RateLimiter:
    def __init__(self) -> None:
        self._requests: defaultdict[int, deque[datetime]] = defaultdict(deque)
        self._writes: defaultdict[int, deque[datetime]] = defaultdict(deque)
        self._failed: deque[datetime] = deque()

    def admit(self, member_id: int, is_write: bool, now: datetime) -> None:
        """Count the request, or raise RateLimited without counting it."""
        requests, writes = self._requests[member_id], self._writes[member_id]
        _prune(requests, RATE_WINDOW, now)
        _prune(writes, RATE_WINDOW, now)
        waits: list[int] = []
        if len(requests) >= DEFAULTS.miniapp_requests_per_10s:
            waits.append(_retry_after(requests[0], RATE_WINDOW, now))
        if is_write and len(writes) >= DEFAULTS.miniapp_writes_per_10s:
            waits.append(_retry_after(writes[0], RATE_WINDOW, now))
        if waits:
            raise RateLimited(max(waits))
        requests.append(now)
        if is_write:
            writes.append(now)

    def failed_auth(self, now: datetime) -> None:
        """Count a failed authentication, or raise RateLimited (and do not count) when 30 are in the window."""
        _prune(self._failed, FAILED_AUTH_WINDOW, now)
        if len(self._failed) >= DEFAULTS.miniapp_failed_auth_per_min:
            raise RateLimited(_retry_after(self._failed[0], FAILED_AUTH_WINDOW, now))
        self._failed.append(now)
