"""Registers T36: the decision advisor, photo comparison and the weekly review (its two jobs and the purge
subscriber).

The dossier store, the analyses cache and the late-result locks are built here, not looked up: wiring modules
load in sorted name order and `decisions` loads before `intelligence`. Two `Dossiers` instances are harmless
(a rebuild is an idempotent upsert on the plant's row). Other packages' protocols are resolved when a call is
made, because they register after ai does.
"""

from __future__ import annotations

import logging
from datetime import datetime, time

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.compare import PhotoComparer
from plantnurse.ai.decision import SqlDecisionAdvisor
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.late import Late
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.container import Container, Interval, Weekly
from plantnurse.domain import events as ev
from plantnurse.domain.ai import DecisionAdvisor, PhotoComparison

logger = logging.getLogger(__name__)

WEEKLY_REVIEW_JOB = "ai.weekly_review"
COLLECT_JOB = "ai.weekly_review_collect"
WEEKLY_AT = time(5, 0)  # contract (ai-routes.md 12), household-local, a starting value
COLLECT_EVERY_S = 600  # contract (ai-routes.md 12), a starting value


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
        cancel=gateway.cancel_batch,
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
