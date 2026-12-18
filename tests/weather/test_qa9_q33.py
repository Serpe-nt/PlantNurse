"""QA round 9 batch Q33: a Cyrillic city name is found (TG-1)."""

from __future__ import annotations

import httpx

from plantnurse.weather.client import OpenMeteoClient
from plantnurse.weather.parse import parse_geocoding

KYIV = {
    "results": [
        {
            "name": "Київ",
            "timezone": "Europe/Kyiv",
            "latitude": 50.45,
            "longitude": 30.52,
            "country": "Україна",
        }
    ]
}


def _client(seen: list[dict[str, str]]) -> OpenMeteoClient:
    def handle(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        if params["language"] == "uk":
            return httpx.Response(200, json=KYIV)
        return httpx.Response(200, json={"generationtime_ms": 0.2})

    return OpenMeteoClient(transport=httpx.MockTransport(handle))


async def test_a_cyrillic_name_is_asked_again_in_ukrainian() -> None:
    seen: list[dict[str, str]] = []
    client = _client(seen)
    found = parse_geocoding(await client.geocode("Київ"))
    await client.aclose()
    assert [c.city for c in found] == ["Київ"]
    assert [p["language"] for p in seen] == ["en", "uk"]
    assert all(set(p) == {"name", "count", "language"} for p in seen)


async def test_a_latin_name_with_no_match_is_asked_once() -> None:
    seen: list[dict[str, str]] = []
    client = _client(seen)
    await client.geocode("Nowhereville")
    await client.aclose()
    assert [p["language"] for p in seen] == ["en"]
