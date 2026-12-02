"""GET /healthz (app.md section 6). The body carries states and ages, never configuration or secrets."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi.responses import JSONResponse
from sqlalchemy import text

from plantnurse.config import DEFAULTS
from plantnurse.container import Container

logger = logging.getLogger(__name__)

DB_CHECK_TIMEOUT_S = 5.0


async def _database_ok(container: Container) -> bool:
    async def ping() -> None:
        async with container.db.session() as session:
            await session.execute(text("SELECT 1"))

    try:
        await asyncio.wait_for(ping(), DB_CHECK_TIMEOUT_S)
    except Exception:
        return False
    return True


async def health_report(container: Container) -> tuple[int, dict[str, Any]]:
    snap = container.heartbeats.snapshot()
    now = container.clock.now()
    limit = DEFAULTS.heartbeat_max_age
    starting = now - snap.started_at < limit

    def beat(at: Any) -> tuple[str, float | None]:
        if at is None:
            return ("starting" if starting else "stale"), None
        age = now - at
        return ("ok" if age < limit else "stale"), round(age.total_seconds(), 1)

    polling_state, polling_age = beat(snap.polling_at)
    if snap.offline:
        polling_state = "offline"
    scheduler_state, scheduler_age = beat(snap.scheduler_at)
    database_ok = await _database_ok(container)

    healthy = (
        polling_state in {"ok", "offline", "starting"}
        and scheduler_state in {"ok", "starting"}
        and database_ok
    )
    body = {
        "status": "ok" if healthy else "fail",
        "checks": {
            "polling": {"state": polling_state, "age_s": polling_age},
            "scheduler": {"state": scheduler_state, "age_s": scheduler_age},
            "database": {"state": "ok" if database_ok else "error"},
        },
    }
    return (200 if healthy else 503), body


def install_health(container: Container) -> None:
    async def healthz() -> JSONResponse:
        status, body = await health_report(container)
        return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})

    container.web.add_api_route("/healthz", healthz, methods=["GET"], include_in_schema=False)
