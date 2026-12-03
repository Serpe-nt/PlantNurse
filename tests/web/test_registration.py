from __future__ import annotations

import importlib
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import plantnurse.web.api as api_package
from tests.web.conftest import Web


async def test_mounts_app_api_and_healthz(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        page = await http.get("/app/")
        me = await http.get("/api/me", headers=web.auth())
        health = await http.get("/healthz")
    assert page.status_code == 200 and b"<title>app</title>" in page.content
    assert me.status_code == 200 and me.json()["is_admin"] is True
    assert health.status_code == 200


@pytest.fixture
def extra_modules(tmp_path: Path) -> Iterator[Path]:
    package = tmp_path / "extra_api"
    package.mkdir()
    (package / "a_with_router.py").write_text(
        "from fastapi import APIRouter\n"
        "router = APIRouter()\n"
        "@router.get('/api/_probe_a')\n"
        "async def probe() -> dict[str, str]:\n"
        "    return {'probe': 'a'}\n"
    )
    (package / "b_without_router.py").write_text("VALUE = 1\n")
    (package / "c_wrong_type.py").write_text("router = 'not a router'\n")
    api_package.__path__.append(str(package))
    importlib.invalidate_caches()
    yield package
    api_package.__path__.remove(str(package))
    for name in ("a_with_router", "b_without_router", "c_wrong_type"):
        sys.modules.pop(f"plantnurse.web.api.{name}", None)


async def test_router_discovery_includes_modules_with_a_router_in_sorted_order(
    web: Web, extra_modules: Path
) -> None:
    app = web.build()
    async with web.client(app) as http:
        probe = await http.get("/api/_probe_a", headers=web.auth())
    assert probe.json() == {"probe": "a"}
    assert len(api_package.discover_routers()) == 4  # a_with_router, household, me, photos
    first_paths = [getattr(r.routes[0], "path", "") for r in api_package.discover_routers()]
    # a_with_router sorts before household, me and photos
    assert first_paths == [
        "/api/_probe_a",
        "/api/household",
        "/api/me",
        "/api/photos/{attachment_id}/thumbnail",
    ]


async def test_a_discovered_route_without_its_own_dependency_still_needs_authentication(
    web: Web, extra_modules: Path
) -> None:
    app = web.build(env="dev", web_dev_bypass=True)
    async with web.client(app) as http:
        bare = await http.get("/api/_probe_a", headers={"X-Forwarded-For": "198.51.100.1"})
        junk = await http.get("/api/_probe_a", headers={"Authorization": "tma junk"})
        non_member = await http.get("/api/_probe_a", headers=web.auth(999))
        signed = await http.get("/api/_probe_a", headers=web.auth())
        bypass = await http.get("/api/_probe_a")  # loopback, no header: the dev bypass still works
    assert (bare.status_code, junk.status_code, non_member.status_code) == (401, 401, 403)
    assert signed.status_code == 200 and bypass.status_code == 200


async def test_the_dependency_is_resolved_once_per_request(web: Web, extra_modules: Path) -> None:
    app = web.build()
    headers = web.auth()
    async with web.client(app) as http:
        # /api/_probe_a has no dependency of its own; /api/me declares current_actor as well.
        # Either way one request is one count: 30 pass, the 31st is refused.
        codes = []
        for i in range(30):
            path = "/api/_probe_a" if i % 2 else "/api/me"
            codes.append((await http.get(path, headers=headers)).status_code)
        over = await http.get("/api/me", headers=headers)
    assert set(codes) == {200}
    assert over.status_code == 429
