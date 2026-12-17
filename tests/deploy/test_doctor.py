"""scripts/doctor.py with a mock transport: no network, and getUpdates is never reachable."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import httpx2
import pytest
from scripts import doctor

from plantnurse.config import Settings

from .conftest import ANTHROPIC_KEY, BOT_TOKEN, META_KEY

CSP = "default-src 'self'; frame-ancestors https://web.telegram.org"


def healthz_body(polling: str = "ok", age: float | None = 12.0) -> dict[str, Any]:
    return {
        "status": "ok",
        "checks": {
            "polling": {"state": polling, "age_s": age},
            "scheduler": {"state": "ok", "age_s": 3.0},
            "database": {"state": "ok"},
        },
    }


class World:
    """What the outside world answers. Every request is recorded; getUpdates fails the test."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        self.username = "test_plant_bot"
        self.webhook_url = ""
        self.chat_ok = True
        self.healthz: Callable[[], httpx.Response] | None = None
        self.public_headers: dict[str, str] = {"content-security-policy": CSP}
        self.public_status = 200
        self.anthropic_missing: set[str] = set()
        self.public_error = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(f"{request.url.host}{request.url.path}")
        host, path = request.url.host, request.url.path
        if host == "api.telegram.org":
            method = path.rsplit("/", 1)[-1]
            assert method != "getUpdates", "the doctor called getUpdates"
            if method == "getMe":
                return httpx.Response(200, json={"ok": True, "result": {"username": self.username}})
            if method == "getWebhookInfo":
                return httpx.Response(200, json={"ok": True, "result": {"url": self.webhook_url}})
            if method == "getChat":
                if self.chat_ok:
                    return httpx.Response(200, json={"ok": True, "result": {"id": 100001}})
                return httpx.Response(
                    400, json={"ok": False, "description": "Bad Request: chat not found"}
                )
        if host == "127.0.0.1" and path == "/healthz":
            if self.healthz is not None:
                return self.healthz()
            return httpx.Response(200, json=healthz_body())
        if host == "api.anthropic.com":
            model = path.rsplit("/", 1)[-1]
            sent = request.headers.get("x-api-key") or request.headers.get("authorization", "")
            assert sent.removeprefix("Bearer ") == ANTHROPIC_KEY
            return httpx.Response(
                404 if model in self.anthropic_missing else 200, json={"id": model}
            )
        if host == "api.open-meteo.com":
            return httpx.Response(200, json={"current": {}})
        if host == "plantnurse.built2spark.com":
            if self.public_error:
                raise httpx.ConnectError("boom")
            return httpx.Response(self.public_status, headers=self.public_headers, text="<html>")
        raise AssertionError(f"unexpected request to {host}{path}")


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def good_env(live: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "ENV": "production",
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "TELEGRAM_BOT_USERNAME": "test_plant_bot",
        "ADMIN_USER_ID": "100001",
        "ANTHROPIC_API_KEY": ANTHROPIC_KEY,
        "META_API_KEY": META_KEY,
        "DATA_DIR": str(live.data_dir),
    }.items():
        monkeypatch.setenv(name, value)


def bridge(world: World) -> Callable[[httpx2.Request], httpx2.Response]:
    """The SDK speaks httpx2: hand its requests to the same World and copy the answer back."""

    def handle(request: httpx2.Request) -> httpx2.Response:
        answer = world(
            httpx.Request(request.method, str(request.url), headers=dict(request.headers))
        )
        return httpx2.Response(answer.status_code, json=answer.json())

    return handle


def run(world: World, capsys: pytest.CaptureFixture[str]) -> tuple[int, str]:
    capsys.readouterr()
    code = doctor.main(
        [],
        transport=httpx.MockTransport(world),
        anthropic_transport=httpx2.MockTransport(bridge(world)),
    )
    return code, capsys.readouterr().out


def status_of(output: str, name: str) -> str:
    (line,) = [
        ln for ln in output.splitlines() if ln.split(" ", 1)[1].strip().startswith(f"{name}:")
    ]
    return line.split()[0]


@pytest.mark.usefixtures("good_env")
def test_a_healthy_deployment_passes(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(world, capsys)
    assert code == 0, out
    assert "FAIL" not in out
    assert status_of(out, "meta") == "SKIP"
    assert status_of(out, "polling") == "PASS"
    assert "api.telegram.org/bot" + BOT_TOKEN + "/getUpdates" not in world.requests


@pytest.mark.usefixtures("good_env")
def test_no_secret_value_is_ever_printed(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    outputs = [run(world, capsys)[1]]
    world.webhook_url = f"https://example.com/hook/{BOT_TOKEN}"
    world.chat_ok = False
    world.public_error = True
    outputs.append(run(world, capsys)[1])
    monkeypatch.setenv("ADMIN_USER_ID", "not-a-number")
    outputs.append(run(world, capsys)[1])
    monkeypatch.delenv("TELEGRAM_BOT_USERNAME")
    outputs.append(run(world, capsys)[1])
    for out in outputs:
        for secret in (BOT_TOKEN, ANTHROPIC_KEY, META_KEY, BOT_TOKEN.split(":")[1]):
            assert secret not in out
    assert "set" in outputs[0]


@pytest.mark.usefixtures("good_env")
@pytest.mark.parametrize(
    "missing", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_USERNAME", "ADMIN_USER_ID", "ANTHROPIC_API_KEY"]
)
def test_a_missing_required_variable_fails(
    missing: str, world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(missing)
    code, out = run(world, capsys)
    assert code == 1
    assert status_of(out, "config") == "FAIL"
    assert f"{missing} missing" in out
    assert not any("getUpdates" in r for r in world.requests)


@pytest.mark.usefixtures("good_env")
def test_a_set_webhook_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.webhook_url = "https://example.com/secret-path"
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "webhook") == "FAIL"
    assert "secret-path" not in out


@pytest.mark.usefixtures("good_env")
def test_a_stale_polling_heartbeat_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.healthz = lambda: httpx.Response(
        503, json={**healthz_body("stale", 400.0), "status": "fail"}
    )
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "polling") == "FAIL"
    assert "stale" in out


@pytest.mark.usefixtures("good_env")
def test_an_app_that_is_not_running_fails_and_getupdates_is_still_not_called(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    def refuse() -> httpx.Response:
        raise httpx.ConnectError("refused")

    world.healthz = refuse
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "polling") == "FAIL"
    assert "not running" in out
    assert not any(r.endswith("getUpdates") for r in world.requests)


@pytest.mark.usefixtures("good_env")
def test_offline_mode_fails_in_production_and_is_skipped_elsewhere(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    world.healthz = lambda: httpx.Response(200, json=healthz_body("offline", None))
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "polling") == "FAIL"
    monkeypatch.setenv("ENV", "test")
    code, out = run(world, capsys)
    assert code == 0 and status_of(out, "polling") == "SKIP"


@pytest.mark.usefixtures("good_env")
def test_a_polling_state_of_starting_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.healthz = lambda: httpx.Response(200, json=healthz_body("starting", None))
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "polling") == "FAIL"


@pytest.mark.usefixtures("good_env")
@pytest.mark.parametrize("value", ["abc", "-5", "0", "12.5", ""])
def test_a_non_numeric_admin_id_fails(
    value: str, world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADMIN_USER_ID", value)
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "admin") == "FAIL"
    assert not any(r.endswith("getChat") for r in world.requests)


@pytest.mark.usefixtures("good_env")
def test_an_admin_who_has_not_started_the_bot_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.chat_ok = False
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "admin") == "FAIL"
    assert "/start" in out


@pytest.mark.usefixtures("good_env")
def test_a_token_for_another_bot_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.username = "someone_elses_bot"
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "telegram") == "FAIL"


@pytest.mark.usefixtures("good_env")
def test_a_missing_model_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.anthropic_missing = {"claude-opus-5-5"}
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "anthropic") == "FAIL"
    assert "claude-opus-5-5" in out


@pytest.mark.usefixtures("good_env")
def test_env_dev_while_the_public_url_answers_fails(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENV", "dev")
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "env") == "FAIL"
    world.public_error = True  # the URL does not answer: ENV=dev is then not exposed
    _, out = run(world, capsys)
    assert status_of(out, "env") == "PASS"


@pytest.mark.usefixtures("good_env")
def test_a_public_url_sending_x_frame_options_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.public_headers = {"content-security-policy": CSP, "X-Frame-Options": "SAMEORIGIN"}
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "public-url") == "FAIL"
    assert "X-Frame-Options" in out


@pytest.mark.usefixtures("good_env")
def test_a_public_url_without_frame_ancestors_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.public_headers = {"content-security-policy": "default-src 'self'"}
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "public-url") == "FAIL"


@pytest.mark.usefixtures("good_env")
def test_a_redirect_is_reported_as_a_redirect_and_not_followed(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    world.public_status = 301
    world.public_headers = {"location": "https://other.example.com/app/?token=hunter2"}
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "public-url") == "FAIL"
    assert "redirect to https://other.example.com " in out
    assert "hunter2" not in out and "example.com/app" not in out  # path and query are not echoed
    assert not any(r.startswith("other.example.com") for r in world.requests)  # not followed
    assert "frame-ancestors" not in out  # no misleading CSP complaint


@pytest.mark.usefixtures("good_env")
def test_a_non_https_miniapp_url_is_refused_without_a_request(
    world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MINIAPP_URL", "http://plantnurse.built2spark.com/app/")
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "public-url") == "FAIL"
    assert "not https" in out
    assert not any(r.startswith("plantnurse.built2spark.com") for r in world.requests)


@pytest.mark.usefixtures("good_env")
def test_a_public_url_that_errors_fails(world: World, capsys: pytest.CaptureFixture[str]) -> None:
    world.public_status = 502
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "public-url") == "FAIL"


@pytest.mark.usefixtures("good_env")
def test_a_missing_database_fails(
    world: World, capsys: pytest.CaptureFixture[str], live: Settings
) -> None:
    live.db_path.unlink()
    for suffix in ("-wal", "-shm"):
        live.db_path.with_name(live.db_path.name + suffix).unlink(missing_ok=True)
    code, out = run(world, capsys)
    assert code == 1 and status_of(out, "database") == "FAIL"


@pytest.mark.usefixtures("good_env")
def test_the_doctor_refuses_to_call_getupdates() -> None:
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    d = doctor.Doctor(client, {})
    with pytest.raises(AssertionError):
        d._telegram("getUpdates")
