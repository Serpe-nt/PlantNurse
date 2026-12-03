from __future__ import annotations

import httpx
from fastapi import Response

from plantnurse.app import App
from tests.web.conftest import Web

CSP = (
    "default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'; "
    "img-src 'self' blob: data:; connect-src 'self'; font-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors https://web.telegram.org"
)


def add_test_routes(app: App) -> None:
    async def boom() -> None:
        raise RuntimeError("secret detail")

    async def sloppy() -> Response:
        response = Response("x")
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Set-Cookie"] = "a=b"
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Cache-Control"] = "public"
        return response

    app.asgi.add_api_route("/api/_boom", boom)
    app.asgi.add_api_route("/api/_sloppy", sloppy)


def check_common(response: httpx.Response) -> None:
    assert response.headers["content-security-policy"] == CSP
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "x-frame-options" not in response.headers
    assert "set-cookie" not in response.headers
    assert "access-control-allow-origin" not in response.headers


async def test_every_kind_of_response_carries_the_headers(web: Web) -> None:
    app = web.build(env="dev")
    add_test_routes(app)
    async with web.client(app) as http:
        responses = {
            "api": await http.get("/api/me", headers=web.auth()),
            "401": await http.get("/api/me"),
            "404": await http.get("/api/nope"),
            "health": await http.get("/healthz"),
            "index": await http.get("/app/index.html"),
            "root": await http.get("/app/"),
            "spa": await http.get("/app/rooms/3"),
            "elsewhere": await http.get("/nothing-here"),
            "asset": await http.get("/app/assets/app-1a2b3c.js"),
            "missing asset": await http.get("/app/assets/gone.js"),
            "boom": await http.get("/api/_boom"),
            "sloppy": await http.get("/api/_sloppy"),
        }
    for name, response in responses.items():
        check_common(response)
        expected = "public, max-age=31536000, immutable" if name == "asset" else "no-store"
        assert response.headers["cache-control"] == expected, name
    assert responses["boom"].status_code == 500
    assert responses["boom"].json() == {"error": "internal"}
    assert "secret detail" not in responses["boom"].text
    assert responses["missing asset"].status_code == 404
    assert responses["elsewhere"].status_code == 404


async def test_redirect_and_405_carry_the_headers(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        redirect = await http.get("/app")
        post = await http.post("/app/")
    assert redirect.status_code == 308 and redirect.headers["location"] == "/app/"
    assert post.status_code == 405
    for response in (redirect, post):
        check_common(response)
        assert response.headers["cache-control"] == "no-store"
