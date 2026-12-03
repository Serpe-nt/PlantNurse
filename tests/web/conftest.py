"""Fixtures of the web tests: the real web package on the core fakes, driven over an ASGI transport.

web.build(...) makes an App with only plantnurse.web registered, the services, engine and care advisor
fakes provided as overrides, and a built-frontend folder; web.client(app) is an httpx client on it;
web.init_data(...) signs initData the way Telegram does (written out again here, not imported)."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest
from PIL import Image

from plantnurse.app import App, build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import Role
from plantnurse.domain.services import Household, Inventory, Photos, Tasks, Users
from tests.fakes.plugin_core import BOT_TOKEN, FakeWorld

ADMIN_TELEGRAM_ID = 100001
HELPER_TELEGRAM_ID = 200002


def write_dist(
    dist: Path, assets: dict[str, bytes], index: bytes = b"<!doctype html><title>app</title>"
) -> None:
    """A built frontend: index.html and the given files under assets/ (replacing what was there)."""
    (dist / "assets").mkdir(parents=True, exist_ok=True)
    for old in (dist / "assets").iterdir():
        old.unlink()
    (dist / "index.html").write_bytes(index)
    for name, data in assets.items():
        (dist / "assets" / name).write_bytes(data)


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), (20, 120, 40)).save(buffer, "PNG")
    return buffer.getvalue()


@dataclass
class Web:
    world: FakeWorld
    clock: ManualClock
    tmp_path: Path
    dist: Path
    apps: list[App] = field(default_factory=list)

    def settings(self, **overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "env": "test",
            "telegram_bot_token": BOT_TOKEN,
            "telegram_bot_username": "test_plant_bot",
            "admin_user_id": ADMIN_TELEGRAM_ID,
            "anthropic_api_key": "sk-ant-api03-dummy",
            "data_dir": self.tmp_path / "data",
            "webapp_dist_dir": self.dist,
        }
        values.update(overrides)
        settings = Settings(_env_file=None, **values)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return settings

    def build(self, **overrides: Any) -> App:
        services = self.world.services
        app = build_app(
            self.settings(**overrides),
            self.clock,
            None,
            None,
            packages=["plantnurse.web"],
            overrides={
                Users: services.users,
                Household: services.household,
                Inventory: services.inventory,
                Tasks: services.tasks,
                Photos: services.photos,
                Engine: self.world.engine,
                CareAdvisor: self.world.advisor,
            },
        )
        self.apps.append(app)
        return app

    def client(self, app: App, peer: str = "127.0.0.1") -> httpx.AsyncClient:
        transport = httpx.ASGITransport(app=app.asgi, client=(peer, 50000))
        return httpx.AsyncClient(transport=transport, base_url="http://app.test")

    async def admin(self) -> Actor:
        return await self.world.admin()

    async def helper(self) -> Actor:
        """A helper member (joined by invite), created once."""
        users = self.world.services.users
        existing = await users.member_by_telegram_id(HELPER_TELEGRAM_ID)
        if existing is not None:
            return member_actor(existing.id, existing.role)
        invite = await users.create_invite(await self.admin())
        member = await users.redeem_invite(invite.code, HELPER_TELEGRAM_ID, "Helper")
        assert member.role is Role.helper
        return member_actor(member.id, member.role)

    def init_data(
        self,
        user_id: int = ADMIN_TELEGRAM_ID,
        *,
        auth_date: datetime | None = None,
        drop: str | None = None,
        extra: dict[str, str] | None = None,
        user: str | None = None,
    ) -> str:
        """initData signed with the test bot token; `drop` removes a field before signing."""
        when = auth_date if auth_date is not None else self.clock.now()
        fields = {
            "auth_date": str(int(when.timestamp())),
            "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
            "user": user if user is not None else json.dumps({"id": user_id, "first_name": "Test"}),
            **(extra or {}),
        }
        if drop is not None:
            fields.pop(drop, None)
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        digest = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return urlencode({**fields, "hash": digest})

    def auth(self, user_id: int = ADMIN_TELEGRAM_ID, **kwargs: Any) -> dict[str, str]:
        return {"Authorization": f"tma {self.init_data(user_id, **kwargs)}"}


@pytest.fixture
async def web(
    fake_services: FakeWorld, manual_clock: ManualClock, tmp_path: Path
) -> AsyncIterator[Web]:
    dist = tmp_path / "dist"
    write_dist(dist, {"app-1a2b3c.js": b"console.log(1)", "app-1a2b3c.css": b"body{}"})
    harness = Web(fake_services, manual_clock, tmp_path, dist)
    await harness.admin()
    yield harness
    for app in harness.apps:
        await app.stop()


def seconds(n: float) -> timedelta:
    return timedelta(seconds=n)
