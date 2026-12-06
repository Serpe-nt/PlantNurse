"""A value SQLite cannot hold is 422 before any service runs (web-api.md section 7 rule 5).

The fakes never touch SQLite, so this proves only that request validation rejects the value."""

from __future__ import annotations

import pytest

from tests.fakes.household import HouseholdIds
from tests.fakes.plugin_core import FakeWorld
from tests.web.conftest import Web
from tests.web.room_fixtures import Json, placement_in, save_in
from tests.web.screen_fixtures import Screens, make_screens


@pytest.fixture
async def screens(web: Web, fake_services: FakeWorld, canonical_household: HouseholdIds) -> Screens:
    return await make_screens(web, fake_services, canonical_household)


BIG = 2**63
OP = "web:bounds-1"
CARE: Json = {"kind": "water", "operation_id": OP}
CASES: list[tuple[str, str, Json | None]] = [
    ("GET", "/api/photos/{big}/thumbnail", None),
    ("GET", "/api/photos/{big}/1568", None),
    ("GET", "/api/plants/{big}", None),
    ("GET", "/api/plants/{big}/timeline", None),
    ("GET", "/api/plants/{big}/outdoor", None),
    ("GET", "/api/plants/{big}/light/monthly", None),
    ("GET", "/api/rooms/{big}", None),
    ("GET", "/api/rooms/1/heatmap?plant_id={big}", None),
    ("GET", "/api/rooms/{big}/heatmap", None),
    ("POST", "/api/occurrences/{big}/snooze", None),
    ("POST", "/api/occurrences/{big}/claim", None),
    ("DELETE", "/api/occurrences/{big}/claim", None),
    ("POST", "/api/alerts/{big}/acknowledge", None),
    ("POST", "/api/undo", {"kind": "care", "id": BIG}),
    ("POST", "/api/plants/{big}/care", CARE),
    ("POST", "/api/plants/1/care", {**CARE, "amount_ml": BIG}),
    ("POST", "/api/plants/1/care", {**CARE, "amount_ml": 2**62}),
    ("POST", "/api/plants/{big}/growth", {"note": "n", "operation_id": OP}),
    (
        "POST",
        "/api/occurrences/1/complete",
        {"seen_care_revision": BIG, "response": "done", "operation_id": OP},
    ),
    (
        "POST",
        "/api/occurrences/{big}/complete",
        {"seen_care_revision": 1, "response": "done", "operation_id": OP},
    ),
    ("PUT", "/api/rooms/1/placements", {"placements": [placement_in(BIG, 1.0, 1.0)]}),
]


@pytest.mark.parametrize(("method", "path", "body"), CASES)
async def test_an_integer_past_sqlite_is_422_before_any_service(
    screens: Screens, method: str, path: str, body: Json | None
) -> None:
    async with screens.session() as api:
        url = path.format(big=BIG)
        response = await {
            "GET": lambda: api.get(url),
            "DELETE": lambda: api.delete(url),
            "POST": lambda: api.post(url, body),
            "PUT": lambda: api.put(url, body or {}),
        }[method]()
    assert response.status_code == 422, response.text
    assert response.json()["error"] == "validation_failed"


async def test_a_revision_past_sqlite_is_422_on_a_room_save(screens: Screens) -> None:
    async with screens.session() as api:
        rid = screens.ids["living_room"]
        room = (await api.get(f"/api/rooms/{rid}")).json()
        response = await api.put(f"/api/rooms/{rid}", {**save_in(room), "expected_revision": BIG})
    assert response.status_code == 422 and response.json()["reason"] == "less_than_equal"
