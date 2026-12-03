from __future__ import annotations

import pytest

from tests.web.conftest import Web

FORWARDING = ["X-Forwarded-For", "x-real-ip", "Forwarded", "CF-Connecting-IP"]


def dev(**extra: object) -> dict[str, object]:
    return {"env": "dev", "web_dev_bypass": True, **extra}


@pytest.mark.parametrize("peer", ["127.0.0.1", "::1"])
async def test_loopback_without_forwarding_headers_acts_as_admin(web: Web, peer: str) -> None:
    app = web.build(**dev())
    async with web.client(app, peer) as http:
        response = await http.get("/api/me")
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


async def test_a_non_loopback_peer_is_refused(web: Web) -> None:
    app = web.build(**dev())
    async with web.client(app, "203.0.113.9") as http:
        response = await http.get("/api/me")
    assert (response.status_code, response.json()["reason"]) == (401, "missing")


@pytest.mark.parametrize("header", FORWARDING)
async def test_a_forwarding_header_refuses_the_bypass(web: Web, header: str) -> None:
    app = web.build(**dev())
    async with web.client(app) as http:
        response = await http.get("/api/me", headers={header: "198.51.100.1"})
    assert response.status_code == 401


async def test_production_env_never_admits(web: Web) -> None:
    app = web.build(env="production")
    async with web.client(app) as http:
        response = await http.get("/api/me")
    assert response.status_code == 401


async def test_dev_without_the_setting_never_admits(web: Web) -> None:
    app = web.build(env="dev")
    async with web.client(app) as http:
        response = await http.get("/api/me")
    assert response.status_code == 401


@pytest.mark.parametrize("env", ["production", "test"])
async def test_register_raises_when_the_bypass_is_on_outside_dev(web: Web, env: str) -> None:
    with pytest.raises(RuntimeError, match="WEB_DEV_BYPASS requires ENV=dev"):
        web.build(env=env, web_dev_bypass=True)


async def test_a_credential_is_always_validated(web: Web) -> None:
    app = web.build(**dev())
    async with web.client(app) as http:
        bad = await http.get("/api/me", headers={"Authorization": "tma garbage"})
        good = await http.get("/api/me", headers=web.auth())
    assert bad.status_code == 401 and good.status_code == 200


async def test_with_no_admin_yet_the_bypass_is_403(web: Web) -> None:
    web.world.services.store.members.clear()
    app = web.build(**dev())
    async with web.client(app) as http:
        response = await http.get("/api/me")
    assert (response.status_code, response.json()) == (403, {"error": "not_a_member"})
