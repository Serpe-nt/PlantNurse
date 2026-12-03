from __future__ import annotations

import hmac
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from plantnurse.web.auth import AuthError, validate_init_data
from tests.web.conftest import HELPER_TELEGRAM_ID, Web


async def get_me(web: Web, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
    app = web.build()
    async with web.client(app) as http:
        return await http.get("/api/me", headers=headers, **kwargs)


async def test_valid_init_data_is_accepted(web: Web) -> None:
    response = await get_me(web, web.auth())
    assert response.status_code == 200
    assert response.json()["role"] == "admin"
    assert "set-cookie" not in response.headers


async def test_helper_is_accepted_as_helper(web: Web) -> None:
    await web.helper()
    response = await get_me(web, web.auth(HELPER_TELEGRAM_ID))
    assert response.json()["role"] == "helper" and response.json()["is_admin"] is False


async def test_a_tampered_field_is_refused(web: Web) -> None:
    init = web.init_data().replace("Test", "Evil")
    response = await get_me(web, {"Authorization": f"tma {init}"})
    assert response.status_code == 401
    assert response.json() == {"error": "unauthenticated", "reason": "bad_hash"}
    assert response.headers["www-authenticate"] == "tma"


async def test_a_tampered_hash_is_refused(web: Web) -> None:
    init = web.init_data()
    flipped = init[:-1] + ("0" if init[-1] != "0" else "1")
    response = await get_me(web, {"Authorization": f"tma {flipped}"})
    assert response.json()["reason"] == "bad_hash"


async def test_a_missing_hash_is_refused(web: Web) -> None:
    init = "&".join(p for p in web.init_data().split("&") if not p.startswith("hash="))
    response = await get_me(web, {"Authorization": f"tma {init}"})
    assert (response.status_code, response.json()["reason"]) == (401, "missing_hash")


@pytest.mark.parametrize(
    ("age_s", "status", "reason"),
    [
        (24 * 3600, 200, None),
        (24 * 3600 + 1, 401, "expired"),
        (-5 * 60, 200, None),
        (-6 * 60, 401, "future"),
    ],
)
async def test_auth_date_freshness(web: Web, age_s: int, status: int, reason: str | None) -> None:
    when = web.clock.now() - timedelta(seconds=age_s)
    response = await get_me(web, web.auth(auth_date=when))
    assert response.status_code == status
    if reason:
        assert response.json()["reason"] == reason


@pytest.mark.parametrize(
    "kwargs",
    [
        {"drop": "auth_date"},
        {"extra": {"auth_date": "yesterday"}},
        {"extra": {"auth_date": "12.5"}},
        {"extra": {"auth_date": "99999999999999999999999"}},
        {"drop": "user"},
        {"user": "not json"},
        {"user": '{"first_name": "x"}'},
        {"user": '{"id": "100001"}'},
        {"user": "[1]"},
    ],
)
async def test_malformed_init_data_is_refused(web: Web, kwargs: dict[str, Any]) -> None:
    response = await get_me(web, web.auth(**kwargs))
    assert (response.status_code, response.json()["reason"]) == (401, "malformed")


async def test_a_repeated_key_is_malformed(web: Web) -> None:
    response = await get_me(web, {"Authorization": f"tma {web.init_data()}&query_id=again"})
    assert response.json()["reason"] == "malformed"


@pytest.mark.parametrize("value", [None, "", "tma", "tma ", "Bearer abc", "tmaX abc"])
async def test_a_missing_or_other_credential_is_refused(web: Web, value: str | None) -> None:
    headers = {} if value is None else {"Authorization": value}
    response = await get_me(web, headers)
    assert (response.status_code, response.json()["reason"]) == (401, "missing")


async def test_scheme_is_case_insensitive(web: Web) -> None:
    response = await get_me(web, {"Authorization": f"TMA {web.init_data()}"})
    assert response.status_code == 200


async def test_a_non_member_is_403(web: Web) -> None:
    response = await get_me(web, web.auth(999))
    assert (response.status_code, response.json()) == (403, {"error": "not_a_member"})


async def test_init_data_in_a_query_or_cookie_is_refused(web: Web) -> None:
    init = web.init_data()
    app = web.build()
    async with web.client(app) as http:
        query = await http.get("/api/me", params={"initData": init, "tma": init})
        cookie = await http.get("/api/me", headers={"Cookie": f"initData={init}; tma={init}"})
        body = await http.request("GET", "/api/me", json={"initData": init})
    for response in (query, cookie, body):
        assert (response.status_code, response.json()["reason"]) == (401, "missing")
        assert "set-cookie" not in response.headers


async def test_the_hash_goes_through_compare_digest(
    web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: Any, b: Any) -> bool:
        calls.append((a, b))
        return real(a, b)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    init = web.init_data()
    response = await get_me(web, {"Authorization": f"tma {init}"})
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0][1] == dict(p.split("=") for p in init.split("&"))["hash"].encode()


async def test_a_removed_member_is_refused_on_the_next_request(web: Web) -> None:
    helper = await web.helper()
    assert helper.member_id is not None
    app = web.build()
    headers = web.auth(HELPER_TELEGRAM_ID)
    async with web.client(app) as http:
        first = await http.get("/api/me", headers=headers)
        await web.world.services.users.remove_member(
            await web.admin(), helper.member_id, purge_conversations=False
        )
        second = await http.get("/api/me", headers=headers)
    assert (first.status_code, second.status_code) == (200, 403)
    assert second.json() == {"error": "not_a_member"}


async def test_unknown_api_path_and_wrong_method_need_no_authentication(web: Web) -> None:
    app = web.build()
    async with web.client(app) as http:
        unknown = await http.get("/api/nope")
        wrong = await http.post("/api/me")
    assert (unknown.status_code, unknown.json()) == (
        404,
        {"error": "not_found", "entity": "route", "id": None},
    )
    assert (wrong.status_code, wrong.json()) == (405, {"error": "method_not_allowed"})


def test_unit_a_non_ascii_hash_is_bad_hash_not_a_crash() -> None:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    for init in ("auth_date=1&hash=%C3%A9&user=%7B%7D", "hash=%F0%9F%8C%B1&auth_date=1"):
        with pytest.raises(AuthError) as error:
            validate_init_data(init, "tok", now)
        assert error.value.reason == "bad_hash"


NASTY_VALUES = [
    {"extra": {"auth_date": "\xb2"}},  # a non-ASCII digit
    {"extra": {"auth_date": "1" * 5000}},  # an absurd integer
    {"extra": {"auth_date": "-1"}},
    {"extra": {"auth_date": ""}},
    {"user": "[" * 50000},  # JSON nested past the recursion limit
    {"user": "\xe9\xe8"},
    {"user": "1" * 5000},
    {"user": '{"id": 1e999}'},
    {"user": '{"id": null}'},
    {"user": ""},
    {"extra": {"\xe9": "\xe8"}},  # a non-ASCII key and value, validly signed
]


@pytest.mark.parametrize("kwargs", NASTY_VALUES)
async def test_unusual_signed_values_never_crash(web: Web, kwargs: dict[str, Any]) -> None:
    response = await get_me(web, web.auth(**kwargs))
    assert response.status_code in (200, 401), response.text
    if response.status_code == 401:
        assert response.json()["reason"] in ("malformed", "expired", "future")


async def test_a_non_ascii_hash_over_http_is_401_and_counts_as_a_failure(web: Web) -> None:
    init = web.init_data()
    mangled = "&".join("hash=%C3%A9" if p.startswith("hash=") else p for p in init.split("&"))
    app = web.build()
    async with web.client(app) as http:
        response = await http.get("/api/me", headers={"Authorization": f"tma {mangled}"})
        codes = [
            (await http.get("/api/me", headers={"Authorization": f"tma {mangled}"})).status_code
            for _ in range(29)
        ]
        over = await http.get("/api/me", headers={"Authorization": f"tma {mangled}"})
    assert (response.status_code, response.json()["reason"]) == (401, "bad_hash")
    assert set(codes) == {401}
    assert over.status_code == 429  # the 31st failure: the first 30 were all counted


@pytest.mark.parametrize(
    "value",
    ["tma \xe9\xe8", "tma =&=&", "tma &", "tma %", "tma auth_date", "tma hash=", "\xe9", " tma x"],
)
async def test_garbage_headers_are_401_never_500(web: Web, value: str) -> None:
    app = web.build()
    async with web.client(app) as http:
        response = await http.get("/api/me", headers=[(b"authorization", value.encode("utf-8"))])
    assert response.status_code == 401
    assert response.json()["error"] == "unauthenticated"
