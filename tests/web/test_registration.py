from __future__ import annotations

import importlib
import pkgutil
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import APIRouter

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
    discovered = api_package.discover_routers()
    # Expected: the router of every module with one, in sorted module-name order. Built from the
    # package itself, so later tasks adding router modules do not change this test.
    names = sorted(i.name for i in pkgutil.iter_modules(api_package.__path__))
    modules = {n: importlib.import_module(f"plantnurse.web.api.{n}") for n in names}
    with_router = [n for n in names if isinstance(getattr(modules[n], "router", None), APIRouter)]
    assert list(discovered) == [modules[n].router for n in with_router]
    assert {"a_with_router", "household", "me", "photos"} <= set(with_router)
    assert not {"b_without_router", "c_wrong_type"} & set(with_router)  # skipped
    assert all(isinstance(r, APIRouter) for r in discovered)
    assert discovered.index(modules["a_with_router"].router) < discovered.index(
        modules["household"].router
    )  # "a_..." sorts before "household"
    assert discovered.index(modules["household"].router) < discovered.index(modules["me"].router)
    assert discovered.index(modules["me"].router) < discovered.index(modules["photos"].router)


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
