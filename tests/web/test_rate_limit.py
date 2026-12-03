from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from fastapi import Depends

from plantnurse.app import App
from plantnurse.domain.actor import Actor
from plantnurse.web.deps import current_actor
from tests.web.conftest import HELPER_TELEGRAM_ID, Web


def add_write_route(app: App) -> None:
    async def write(actor: Annotated[Actor, Depends(current_actor)]) -> dict[str, bool]:
        return {"ok": True}

    app.asgi.add_api_route("/api/_write", write, methods=["POST", "PUT", "PATCH", "DELETE"])


async def test_the_31st_request_in_10_seconds_gets_429(web: Web) -> None:
    app = web.build()
    headers = web.auth()
    async with web.client(app) as http:
        codes = [
            (await http.get("/api/attributions", headers=headers)).status_code for _ in range(30)
        ]
        over = await http.get("/api/attributions", headers=headers)
        web.clock.advance(timedelta(seconds=4))
        still = await http.get("/api/attributions", headers=headers)
        web.clock.advance(timedelta(seconds=6))
        later = await http.get("/api/attributions", headers=headers)
    assert set(codes) == {200}
    assert over.status_code == 429
    assert over.headers["retry-after"] == "10"
    assert over.json() == {"error": "rate_limited", "retry_after_s": 10}
    assert still.headers["retry-after"] == "6"
    assert later.status_code == 200


async def test_another_member_is_unaffected(web: Web) -> None:
    await web.helper()
    app = web.build()
    async with web.client(app) as http:
        for _ in range(31):
            await http.get("/api/attributions", headers=web.auth())
        other = await http.get("/api/attributions", headers=web.auth(HELPER_TELEGRAM_ID))
    assert other.status_code == 200


async def test_the_6th_write_in_10_seconds_gets_429_and_reads_still_pass(web: Web) -> None:
    app = web.build()
    add_write_route(app)
    headers = web.auth()
    async with web.client(app) as http:
        codes = [(await http.post("/api/_write", headers=headers)).status_code for _ in range(5)]
        sixth = await http.post("/api/_write", headers=headers)
        put = await http.put("/api/_write", headers=headers)
        read = await http.get("/api/attributions", headers=headers)
        web.clock.advance(timedelta(seconds=10))
        again = await http.delete("/api/_write", headers=headers)
    assert codes == [200] * 5
    assert sixth.status_code == 429 and sixth.headers["retry-after"] == "10"
    assert put.status_code == 429
    assert read.status_code == 200
    assert again.status_code == 200


async def test_refused_requests_are_not_counted(web: Web) -> None:
    app = web.build()
    add_write_route(app)
    headers = web.auth()
    async with web.client(app) as http:
        for _ in range(5):
            await http.post("/api/_write", headers=headers)
        for _ in range(10):
            assert (await http.post("/api/_write", headers=headers)).status_code == 429
        web.clock.advance(timedelta(seconds=10))
        assert (await http.post("/api/_write", headers=headers)).status_code == 200


async def test_the_31st_failed_authentication_in_a_minute_gets_429(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        codes = [(await http.get("/api/me")).status_code for _ in range(30)]
        over = await http.get("/api/me", headers={"Authorization": "tma junk"})
        member = await http.get(
            "/api/me", headers=web.auth()
        )  # authenticates: never refused by this limit
        web.clock.advance(timedelta(seconds=60))
        later = await http.get("/api/me")
    assert set(codes) == {401}
    assert over.status_code == 429
    assert over.headers["retry-after"] == "60"
    assert member.status_code == 200
    assert later.status_code == 401
