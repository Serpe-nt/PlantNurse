"""Registers T36: the decision advisor, photo comparison and the weekly review (its two jobs and the purge
subscriber).

The dossier store, the analyses cache and the late-result locks are built here, not looked up: wiring modules
load in sorted name order and `decisions` loads before `intelligence`. Two `Dossiers` instances are harmless
(a rebuild is an idempotent upsert on the plant's row). Other packages' protocols are resolved when a call is
made, because they register after ai does.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time
from typing import Any

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.compare import PhotoComparer
from plantnurse.ai.decision import SqlDecisionAdvisor
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.late import Late
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.ai.routes import SDK_MAX_RETRIES, TIMEOUT_BATCH_RETRIEVE_S
from plantnurse.container import Container, Interval, Weekly
from plantnurse.domain import events as ev
from plantnurse.domain.ai import DecisionAdvisor, PhotoComparison
from plantnurse.domain.errors import AIUnavailable

logger = logging.getLogger(__name__)

WEEKLY_REVIEW_JOB = "ai.weekly_review"
COLLECT_JOB = "ai.weekly_review_collect"
WEEKLY_AT = time(5, 0)  # contract (ai-routes.md 12), household-local, a starting value
COLLECT_EVERY_S = 600  # contract (ai-routes.md 12), a starting value


def batch_canceller(client: Any | None) -> Callable[[str], Awaitable[None]]:
    """Cancel a Message Batch. The gateway has no such call (T12), so this one goes to the client."""

    async def cancel(batch_id: str) -> None:
        if client is None:
            raise AIUnavailable("no AI client is configured")
        try:
            await client.with_options(
                timeout=TIMEOUT_BATCH_RETRIEVE_S, max_retries=SDK_MAX_RETRIES
            ).messages.batches.cancel(batch_id)
        except (
            Exception
        ) as exc:  # the SDK's errors and any foreign one alike: collect retries next tick
            logger.warning("batch cancel failed", extra={"error_type": type(exc).__name__})
            raise AIUnavailable(f"batch cancel failed ({type(exc).__name__})") from exc

    return cancel


def register(container: Container) -> None:
    ports = Ports(container.get, container.has)
    gateway = container.get(Gateway)
    analyses = Analyses(container.db, container.clock)
    late = Late(analyses)
    dossiers = Dossiers(db=container.db, clock=container.clock, ports=ports)
    container.provide(DecisionAdvisor, SqlDecisionAdvisor(gateway=gateway, dossiers=dossiers))
    container.provide(
        PhotoComparison,
        PhotoComparer(
            gateway=gateway, analyses=analyses, late=late, dossiers=dossiers, ports=ports
        ),
    )
    reviewer = WeeklyReviewer(
        gateway=gateway,
        analyses=analyses,
        late=late,
        dossiers=dossiers,
        ports=ports,
        clock=container.clock,
        db=container.db,
        state=container.state_for("ai"),
        cancel=batch_canceller(container.ai_client),
    )
    container.provide(WeeklyReviewer, reviewer)

    async def weekly(now: datetime) -> None:
        await reviewer.run(now)

    async def collect(now: datetime) -> None:
        await reviewer.collect(now)

    async def purge(event: ev.PlantPurgedEvent) -> None:
        await reviewer.purge_plant(event.plant_id)

    container.jobs.add(WEEKLY_REVIEW_JOB, Weekly(weekday=1, at=WEEKLY_AT), (), weekly)
    container.jobs.add(COLLECT_JOB, Interval(COLLECT_EVERY_S), (), collect)
    container.events.subscribe(ev.PlantPurgedEvent, "ai.review_purge_plant", purge)
