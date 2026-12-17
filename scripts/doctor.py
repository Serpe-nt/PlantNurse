"""Find misconfiguration. Run inside the container:

    docker compose exec -T plantnurse python scripts/doctor.py

One line per check: PASS, FAIL or SKIP with a reason. Exit 1 if any check fails. Secret values are
never printed (tokens and keys appear only as "set" or "missing").

The doctor NEVER calls getUpdates. A second getUpdates caller would end the live bot's long poll
with HTTP 409, which the application treats as fatal. The polling heartbeat is read from the
local /healthz instead.
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from plantnurse.config import Settings, SettingsError
from plantnurse.db.backup import sqlite_ro_uri
from plantnurse.db.migrate import migration_status

TELEGRAM_API = "https://api.telegram.org"
ANTHROPIC_API = "https://api.anthropic.com"
ANTHROPIC_VERSION = "2023-06-01"  # the Models endpoint behaves the same on every API version
MODELS = ("claude-sonnet-5-5", "claude-opus-5-5")  # CLAUDE.md: the two model IDs in use
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
REQUIRED = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_USERNAME", "ADMIN_USER_ID", "ANTHROPIC_API_KEY")
SECRET_VARS = ("TELEGRAM_BOT_TOKEN", "ANTHROPIC_API_KEY", "META_API_KEY", "PLANTNET_API_KEY")
FORBIDDEN_TELEGRAM_METHODS = frozenset({"getUpdates"})  # see the module docstring
USER_AGENT = "plantnurse-doctor"

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


def _error_kind(exc: Exception) -> str:
    """The exception's type only: httpx messages can carry URLs, and Telegram URLs carry the token."""
    return type(exc).__name__


class Doctor:
    def __init__(self, client: httpx.Client, env: dict[str, str]) -> None:
        self.client = client
        self.env = env
        self.settings: Settings | None = None
        self.public_answers = False
        self.secrets = [env[v] for v in SECRET_VARS if env.get(v)]

    # -- helpers ----------------------------------------------------------------------------

    def redact(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text

    def _telegram(self, method: str, **params: str | int) -> tuple[dict[str, Any] | None, str]:
        """Call a Bot API method. Returns (result, "") or (None, reason)."""
        if method in FORBIDDEN_TELEGRAM_METHODS:
            raise AssertionError(f"the doctor must never call {method}")
        assert self.settings is not None
        token = self.settings.telegram_bot_token.get_secret_value()
        try:
            response = self.client.get(f"{TELEGRAM_API}/bot{token}/{method}", params=params)
        except httpx.HTTPError as exc:
            return None, f"Telegram did not answer ({_error_kind(exc)})"
        try:
            body = response.json()
        except ValueError:
            return None, f"Telegram sent an unreadable answer (HTTP {response.status_code})"
        if not isinstance(body, dict) or not body.get("ok"):
            description = body.get("description", "") if isinstance(body, dict) else ""
            return None, f"HTTP {response.status_code} {description}".strip()
        result = body.get("result")
        return (result if isinstance(result, dict) else {}), ""

    def _needs_settings(self, name: str) -> Check | None:
        if self.settings is None:
            return Check(name, SKIP, "the configuration check failed")
        return None

    # -- checks -----------------------------------------------------------------------------

    def configuration(self) -> Check:
        shown = ", ".join(
            f"{v} {'set' if self.env.get(v) else 'missing'}" for v in (*REQUIRED, "META_API_KEY")
        )
        try:
            self.settings = Settings(_env_file=None)
        except SettingsError as exc:  # names variables, never values
            return Check("config", FAIL, f"{exc} ({shown})")
        return Check("config", PASS, shown)

    def database(self) -> Check:
        if (skip := self._needs_settings("database")) is not None:
            return skip
        assert self.settings is not None
        path = self.settings.db_path
        if not path.is_file():
            return Check("database", FAIL, f"no database file at {path} (has the app started?)")
        try:
            conn = sqlite3.connect(sqlite_ro_uri(path), uri=True, timeout=5)
            try:
                rows = conn.execute("PRAGMA integrity_check").fetchall()
            finally:
                conn.close()
            status = migration_status(self.settings)
        except sqlite3.Error as exc:
            return Check("database", FAIL, f"cannot read the database ({_error_kind(exc)})")
        if rows != [("ok",)]:
            return Check("database", FAIL, "integrity_check reports problems")
        if not status.at_head:
            return Check("database", FAIL, f"migrations at {status.current}, head is {status.head}")
        return Check("database", PASS, f"integrity ok, migrations at head ({status.head})")

    def telegram_get_me(self) -> Check:
        if (skip := self._needs_settings("telegram")) is not None:
            return skip
        assert self.settings is not None
        me, reason = self._telegram("getMe")
        if me is None:
            return Check("telegram", FAIL, f"getMe failed: {reason}")
        username = str(me.get("username", ""))
        wanted = self.settings.telegram_bot_username
        if username.lower() != wanted.lstrip("@").lower():
            return Check(
                "telegram",
                FAIL,
                f"the token belongs to @{username}, TELEGRAM_BOT_USERNAME says @{wanted}",
            )
        return Check("telegram", PASS, f"getMe ok, bot is @{username}")

    def webhook(self) -> Check:
        if (skip := self._needs_settings("webhook")) is not None:
            return skip
        info, reason = self._telegram("getWebhookInfo")
        if info is None:
            return Check("webhook", FAIL, f"getWebhookInfo failed: {reason}")
        if info.get("url"):  # the URL itself is not printed: it may hold a secret path
            return Check(
                "webhook",
                FAIL,
                "a webhook is set; polling cannot work. Remove it with deleteWebhook",
            )
        return Check("webhook", PASS, "no webhook is set")

    def polling(self) -> Check:
        if (skip := self._needs_settings("polling")) is not None:
            return skip
        assert self.settings is not None
        url = f"http://127.0.0.1:{self.settings.web_port}/healthz"
        try:
            response = self.client.get(url)
            body = response.json()
            polling = body["checks"]["polling"]
            state = str(polling["state"])
            age = polling.get("age_s")
            others = f"scheduler {body['checks']['scheduler']['state']}, database {body['checks']['database']['state']}"
        except httpx.HTTPError as exc:
            return Check(
                "polling",
                FAIL,
                f"the app is not running: /healthz did not answer ({_error_kind(exc)})",
            )
        except (ValueError, KeyError, TypeError):
            return Check("polling", FAIL, "/healthz answered with an unexpected body")
        age_text = f"{age} s ago" if age is not None else "no heartbeat yet"
        if state == "ok":
            return Check("polling", PASS, f"last getUpdates {age_text}; {others}")
        if state == "offline":
            if self.settings.env == "production":
                return Check("polling", FAIL, "TELEGRAM_OFFLINE=1: the bot is not polling")
            return Check("polling", SKIP, "TELEGRAM_OFFLINE=1 (not production)")
        if state == "starting":
            return Check(
                "polling", FAIL, "no getUpdates has completed yet; wait a minute and run again"
            )
        return Check("polling", FAIL, f"polling heartbeat is {state} ({age_text}); {others}")

    def admin(self) -> Check:
        raw = self.env.get("ADMIN_USER_ID", "")
        if not raw.isascii() or not raw.isdigit() or int(raw) <= 0:
            return Check("admin", FAIL, "ADMIN_USER_ID is not a positive number")
        if self.settings is None:
            return Check("admin", SKIP, "the configuration check failed")
        chat, reason = self._telegram("getChat", chat_id=int(raw))
        if chat is None:
            hint = (
                ""
                if reason.startswith("Telegram did not answer")
                else "; has the admin sent /start to the bot?"
            )
            return Check("admin", FAIL, f"getChat for ADMIN_USER_ID failed ({reason}){hint}")
        return Check("admin", PASS, "ADMIN_USER_ID is numeric and the admin has started the bot")

    def anthropic(self) -> Check:
        if (skip := self._needs_settings("anthropic")) is not None:
            return skip
        assert self.settings is not None
        headers = {
            "x-api-key": self.settings.anthropic_api_key.get_secret_value(),
            "anthropic-version": ANTHROPIC_VERSION,
        }
        problems: list[str] = []
        for model in MODELS:  # a model lookup: free, unlike a message
            try:
                response = self.client.get(f"{ANTHROPIC_API}/v1/models/{model}", headers=headers)
            except httpx.HTTPError as exc:
                return Check("anthropic", FAIL, f"no answer ({_error_kind(exc)})")
            if response.status_code != 200:
                problems.append(f"{model}: HTTP {response.status_code}")
        if problems:
            return Check("anthropic", FAIL, "; ".join(problems))
        return Check("anthropic", PASS, "key accepted; " + ", ".join(MODELS) + " found")

    def open_meteo(self) -> Check:
        try:
            response = self.client.get(
                OPEN_METEO_URL,
                params={
                    "latitude": 52.52,
                    "longitude": 13.41,
                    "current": "temperature_2m",
                    "timeformat": "unixtime",
                },
            )
        except httpx.HTTPError as exc:
            return Check("open-meteo", FAIL, f"no answer ({_error_kind(exc)})")
        if response.status_code != 200:
            return Check("open-meteo", FAIL, f"HTTP {response.status_code}")
        return Check("open-meteo", PASS, "reachable")

    def meta(self) -> Check:
        if not self.env.get("META_API_KEY"):
            return Check("meta", SKIP, "META_API_KEY is not set (art generation stays off)")
        # Meta's developer docs (dev.meta.ai, read 2026-12) document a billed image endpoint
        # ($0.01 per image) and a List models page that does not say it is free. Without a call
        # documented as free, none is made.
        return Check(
            "meta",
            SKIP,
            "key is set; Meta documents no key check that is stated to cost nothing, so none is made",
        )

    def public_url(self) -> Check:
        if (skip := self._needs_settings("public-url")) is not None:
            return skip
        assert self.settings is not None
        url = str(self.settings.miniapp_url)
        scheme = urlsplit(url).scheme
        if scheme != "https":
            return Check(
                "public-url",
                FAIL,
                f"MINIAPP_URL uses {scheme or 'no scheme'}://, not https; Telegram needs https "
                "(nothing was requested)",
            )
        try:
            response = self.client.get(url)  # redirects are never followed
        except httpx.HTTPError as exc:
            return Check("public-url", FAIL, f"{url} did not answer ({_error_kind(exc)})")
        self.public_answers = response.status_code < 400
        if 300 <= response.status_code < 400:
            target = response.headers.get("location", "")
            parts = urlsplit(target)  # scheme, host and path only: a query could hold anything
            shown = f"{parts.scheme + '://' if parts.scheme else ''}{parts.netloc}{parts.path}"
            return Check(
                "public-url",
                FAIL,
                f"{url} answered HTTP {response.status_code}, a redirect to {shown or 'no target'} "
                "(not followed); the Mini App URL itself must answer 200",
            )
        if not self.public_answers:
            return Check("public-url", FAIL, f"{url} answered HTTP {response.status_code}")
        if "x-frame-options" in response.headers:
            return Check(
                "public-url",
                FAIL,
                "the response has X-Frame-Options: the Mini App cannot load in Telegram Web "
                "(an Nginx include is adding it)",
            )
        if "frame-ancestors" not in response.headers.get("content-security-policy", ""):
            return Check(
                "public-url",
                FAIL,
                "the response has no Content-Security-Policy with frame-ancestors",
            )
        return Check(
            "public-url",
            PASS,
            f"{url} answers over HTTPS; CSP frame-ancestors present; no X-Frame-Options",
        )

    def environment(self) -> Check:
        if self.settings is None:
            return Check("env", SKIP, "the configuration check failed")
        if self.settings.env == "dev" and self.public_answers:
            return Check(
                "env", FAIL, "ENV=dev while the public URL answers; set ENV=production in .env"
            )
        return Check("env", PASS, f"ENV={self.settings.env}")

    def run(self) -> list[Check]:
        steps: list[Callable[[], Check]] = [
            self.configuration,
            self.database,
            self.telegram_get_me,
            self.webhook,
            self.polling,
            self.admin,
            self.anthropic,
            self.open_meteo,
            self.meta,
            self.public_url,
            self.environment,  # after public_url: it needs to know whether the URL answered
        ]
        return [step() for step in steps]


def main(argv: list[str] | None = None, *, transport: httpx.BaseTransport | None = None) -> int:
    parser = argparse.ArgumentParser(prog="doctor.py", description="Check the deployment.")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds per request")
    args = parser.parse_args(argv)
    with httpx.Client(
        transport=transport, timeout=args.timeout, headers={"User-Agent": USER_AGENT}
    ) as client:
        doctor = Doctor(client, dict(os.environ))
        checks = doctor.run()
    for check in checks:
        print(doctor.redact(f"{check.status}  {check.name}: {check.detail}"))
    failed = sum(1 for c in checks if c.status == FAIL)
    print(
        f"{failed} failed, {sum(1 for c in checks if c.status == PASS)} passed, "
        f"{sum(1 for c in checks if c.status == SKIP)} skipped"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
