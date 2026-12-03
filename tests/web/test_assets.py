from __future__ import annotations

import json
from pathlib import Path

from plantnurse.domain.canonical import canonical_json, content_hash
from tests.web.conftest import Web, write_dist

R1 = {"app-r1.js": b"one", "app-r1.css": b"c1"}
R2 = {"app-r2.js": b"two", "app-r2.css": b"c2"}
R3 = {"app-r3.js": b"three"}


def release(web: Web, assets: dict[str, bytes]) -> Path:
    write_dist(web.dist, assets)
    web.build()
    return web.tmp_path / "data" / "webapp"


def on_disk(root: Path) -> list[str]:
    return sorted(p.name for p in (root / "assets").iterdir())


async def served(web: Web, name: str) -> int:
    app = web.apps[-1]
    async with web.client(app) as http:
        return (await http.get(f"/app/assets/{name}")).status_code


async def test_previous_release_still_serves_and_the_one_before_is_gone(web: Web) -> None:
    root = release(web, R1)
    assert on_disk(root) == sorted(R1)
    root = release(web, R2)
    assert await served(web, "app-r1.js") == 200  # the phone still holding the old index.html
    assert await served(web, "app-r2.js") == 200
    assert on_disk(root) == sorted(R1 | R2)
    root = release(web, R3)
    assert await served(web, "app-r1.js") == 404
    assert await served(web, "app-r2.js") == 200
    assert await served(web, "app-r3.js") == 200
    assert on_disk(root) == sorted(R2 | R3)
    assert sorted(p.name for p in (root / "manifests").iterdir()) == sorted(
        f"{content_hash(sorted(r))[:16]}.json" for r in (R2, R3)
    )


async def test_assets_are_served_from_the_data_volume_not_the_image(web: Web) -> None:
    release(web, R1)
    for p in (web.dist / "assets").iterdir():
        p.unlink()
    assert await served(web, "app-r1.js") == 200


async def test_manifest_and_state_are_deterministic_and_sorted(web: Web) -> None:
    root = release(web, {"b-2.js": b"b", "a-1.js": b"a"})
    first = content_hash(["a-1.js", "b-2.js"])[:16]
    manifest = (root / "manifests" / f"{first}.json").read_bytes()
    assert manifest == canonical_json({"files": ["a-1.js", "b-2.js"], "release_id": first})
    assert json.loads(manifest)["files"] == ["a-1.js", "b-2.js"]
    assert (root / "releases.json").read_bytes() == canonical_json(
        {"current": first, "previous": None}
    )
    root = release(web, R2)
    second = content_hash(sorted(R2))[:16]
    assert (root / "releases.json").read_bytes() == canonical_json(
        {"current": second, "previous": first}
    )


async def test_a_restart_of_the_same_image_keeps_the_previous_release(web: Web) -> None:
    release(web, R1)
    root = release(web, R2)
    state = (root / "releases.json").read_bytes()
    root = release(web, R2)  # same image again
    assert (root / "releases.json").read_bytes() == state
    assert await served(web, "app-r1.js") == 200


async def test_a_missing_file_of_the_current_release_is_copied_back(web: Web) -> None:
    root = release(web, R1)
    (root / "assets" / "app-r1.js").unlink()
    release(web, R1)
    assert await served(web, "app-r1.js") == 200


async def test_files_named_by_no_manifest_are_deleted(web: Web) -> None:
    root = release(web, R1)
    (root / "assets" / "stray.js").write_bytes(b"x")
    release(web, R2)
    assert "stray.js" not in on_disk(root)


async def test_no_build_means_404_and_no_retention(web: Web) -> None:
    (web.dist / "index.html").unlink()
    app = web.build()
    async with web.client(app) as http:
        page = await http.get("/app/")
        asset = await http.get("/app/assets/app-1a2b3c.js")
        api = await http.get("/api/me", headers=web.auth())
    assert page.status_code == asset.status_code == 404
    assert page.json() == {"error": "not_found", "entity": "webapp", "id": None}
    assert api.status_code == 200
    assert not (web.tmp_path / "data" / "webapp").exists()


async def test_spa_fallback_and_static_files(web: Web) -> None:
    (web.dist / "favicon.svg").write_bytes(b"<svg/>")
    app = web.build()
    async with web.client(app) as http:
        deep = await http.get("/app/plants/7?x=1")
        icon = await http.get("/app/favicon.svg")
        js = await http.get("/app/assets/app-1a2b3c.js")
        css = await http.get("/app/assets/app-1a2b3c.css")
        head = await http.head("/app/")
    assert deep.status_code == 200 and deep.headers["content-type"] == "text/html; charset=utf-8"
    assert deep.content == (web.dist / "index.html").read_bytes()
    assert icon.headers["content-type"] == "image/svg+xml" and icon.content == b"<svg/>"
    assert js.headers["content-type"] == "text/javascript; charset=utf-8"
    assert css.headers["content-type"] == "text/css; charset=utf-8"
    assert head.status_code == 200


async def test_assets_never_fall_back_and_names_are_checked(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        for path in (
            "/app/assets",
            "/app/assets/",
            "/app/assets/missing.js",
            "/app/assets/sub/app-1a2b3c.js",
            "/app/assets/..%2f..%2fetc%2fpasswd",
            "/app/assets/a%20b.js",
            "/app/assets/%2e%2e",
        ):
            response = await http.get(path)
            assert response.status_code == 404, path
            assert b"<title>" not in response.content
