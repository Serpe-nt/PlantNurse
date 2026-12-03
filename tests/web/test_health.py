"""/healthz belongs to the foundation; these tests show it works under the web package's middleware."""

from __future__ import annotations

from datetime import timedelta

from tests.web.conftest import Web, seconds


def beat(web: Web, app_polling: float | None, scheduler: float | None, app) -> None:  # type: ignore[no-untyped-def]
    now = web.clock.now()
    if app_polling is not None:
        app.container.heartbeats.record_polling(now - seconds(app_polling))
    if scheduler is not None:
        app.container.heartbeats.record_scheduler(now - seconds(scheduler))


async def test_green_at_119_seconds(web: Web) -> None:
    app = web.build()
    beat(web, 119, 119, app)
    async with web.client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"]["polling"] == {"state": "ok", "age_s": 119.0}
    assert body["checks"]["database"] == {"state": "ok"}
    assert response.headers["cache-control"] == "no-store"


async def test_red_when_polling_is_121_seconds_old(web: Web) -> None:
    app = web.build()
    beat(web, 121, 1, app)
    web.clock.advance(timedelta(seconds=0))
    async with web.client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 503
    assert response.json()["checks"]["polling"]["state"] == "stale"


async def test_red_when_scheduler_is_121_seconds_old(web: Web) -> None:
    app = web.build()
    beat(web, 1, 121, app)
    async with web.client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 503
    assert response.json()["checks"]["scheduler"]["state"] == "stale"


async def test_red_when_the_database_query_fails(web: Web) -> None:
    app = web.build()
    beat(web, 1, 1, app)
    await app.container.db.close()
    async with web.client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] == {"state": "error"}


async def test_offline_mode_reports_offline_and_stays_green(web: Web) -> None:
    app = web.build(telegram_offline=True)
    beat(web, None, 5, app)
    web.clock.advance(timedelta(minutes=10))
    app.container.heartbeats.record_scheduler(web.clock.now())
    async with web.client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 200
    assert response.json()["checks"]["polling"] == {"state": "offline", "age_s": None}


async def test_offline_mode_still_fails_on_a_stale_scheduler(web: Web) -> None:
    app = web.build(telegram_offline=True)
    beat(web, None, 121, app)
    async with web.client(app) as http:
        response = await http.get("/healthz")
    assert response.status_code == 503


async def test_body_holds_states_and_ages_only(web: Web) -> None:
    app = web.build()
    beat(web, 1, 1, app)
    async with web.client(app) as http:
        body = (await http.get("/healthz")).json()
    assert set(body) == {"status", "checks"}
    assert set(body["checks"]) == {"polling", "scheduler", "database"}
