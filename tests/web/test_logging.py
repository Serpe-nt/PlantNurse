from __future__ import annotations

import logging

import pytest

from tests.web.conftest import Web


async def test_no_record_carries_the_credential(web: Web, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    init = web.init_data()
    digest = dict(part.split("=") for part in init.split("&"))["hash"]
    bad = web.init_data().replace("Test", "Evil")
    app = web.build(env="dev", web_dev_bypass=True)
    async with web.client(app) as http:
        await http.get("/api/me", headers={"Authorization": f"tma {init}"})
        await http.get("/api/me", headers={"Authorization": f"tma {bad}"})
        await http.get("/api/me", headers=web.auth(999))
        await http.get("/api/me")
        await http.get("/api/me", headers={"Authorization": "tma junk"})
    assert caplog.records
    for record in caplog.records:
        text = record.getMessage() + repr(sorted(record.__dict__.items(), key=lambda kv: kv[0]))
        for secret in (init, bad, digest, "tma ", "Authorization", "query_id", "AAHdF6IQ"):
            assert secret not in text, (record.name, secret)


async def test_records_name_the_route_and_the_member(
    web: Web, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    app = web.build()
    async with web.client(app) as http:
        await http.get("/api/me", headers=web.auth())
        await http.get("/api/me")
    extras = [r.__dict__ for r in caplog.records if r.name == "plantnurse.web.deps"]
    assert any(e.get("route") == "/api/me" and e.get("member_id") for e in extras)
    assert any(e.get("reason") == "missing" for e in extras)
