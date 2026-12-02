from __future__ import annotations

import asyncio
import fcntl
import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from plantnurse.app import App, Loop, build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.supervisor import EXIT_LOOP_ENDED, EXIT_OK, run_app

from .conftest import BOT_TOKEN


class FakeLoops:
    """Replaces the three loops: each runs until stopped, recording the order of stops."""

    def __init__(self, app: App) -> None:
        self.stops: list[str] = []
        self.events = {name: asyncio.Event() for name in ("polling", "scheduler", "web")}
        for name in self.events:
            app.loops[name] = Loop(name, self._runner(name), self._stopper(name))
        app.container.on_shutdown(self._hook(app))
        self.db_open_at_hook: bool | None = None

    def _runner(self, name: str) -> Callable[[], Awaitable[None]]:
        async def run() -> None:
            await self.events[name].wait()

        return run

    def _stopper(self, name: str) -> Callable[[], Awaitable[None]]:
        async def stop() -> None:
            self.stops.append(name)
            self.events[name].set()

        return stop

    def _hook(self, app: App) -> Callable[[], Awaitable[None]]:
        async def hook() -> None:
            self.stops.append("hooks")
            self.db_open_at_hook = not app.container.db.closed

        return hook


@pytest.fixture
def app(settings: Settings, clock: ManualClock) -> App:
    return build_app(settings, clock, None, None, packages=[])


async def test_ending_the_scheduler_stops_the_rest_and_returns_one(app: App) -> None:
    fakes = FakeLoops(app)
    task = asyncio.create_task(run_app(app, install_signals=False))
    await asyncio.sleep(0.3)
    fakes.events["scheduler"].set()  # the loop ends by itself
    assert await asyncio.wait_for(task, 10) == EXIT_LOOP_ENDED
    assert fakes.stops == ["polling", "scheduler", "web", "hooks"]
    assert app.ended == ["scheduler"]
    assert app.container.db.closed and fakes.db_open_at_hook


async def test_ending_the_web_loop_does_the_same(app: App) -> None:
    fakes = FakeLoops(app)
    task = asyncio.create_task(run_app(app, install_signals=False))
    await asyncio.sleep(0.3)
    fakes.events["web"].set()
    assert await asyncio.wait_for(task, 10) == EXIT_LOOP_ENDED
    assert fakes.stops == ["polling", "scheduler", "web", "hooks"]
    assert app.container.db.closed


async def test_a_shutdown_request_stops_in_order_and_returns_zero(app: App) -> None:
    fakes = FakeLoops(app)
    shutdown = asyncio.Event()
    task = asyncio.create_task(run_app(app, shutdown=shutdown, install_signals=False))
    await asyncio.sleep(0.3)
    shutdown.set()  # what the SIGTERM and SIGINT handlers do
    assert await asyncio.wait_for(task, 10) == EXIT_OK
    assert fakes.stops == ["polling", "scheduler", "web", "hooks"]
    assert app.ended == [] and app.container.db.closed


async def test_a_failed_startup_returns_one_and_still_shuts_down(app: App) -> None:
    async def bad() -> None:
        raise RuntimeError("no")

    app.container.on_startup(bad)
    assert await asyncio.wait_for(run_app(app, install_signals=False), 10) == EXIT_LOOP_ENDED
    assert app.container.db.closed


# -- real processes -----------------------------------------------------------------------------


def free_port() -> int:
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def process_env(tmp_path: Path, port: int, **extra: str) -> dict[str, str]:
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "ENV": "dev",
        "TELEGRAM_BOT_TOKEN": BOT_TOKEN,
        "TELEGRAM_BOT_USERNAME": "x",
        "ADMIN_USER_ID": "100001",
        "ANTHROPIC_API_KEY": "dummy",
        "DATA_DIR": str(tmp_path / "data"),
        "TELEGRAM_OFFLINE": "1",
        "WEB_HOST": "127.0.0.1",
        "WEB_PORT": str(port),
        **extra,
    }


@contextmanager
def run_process(env: dict[str, str], cwd: Path) -> Iterator[subprocess.Popen[str]]:
    proc = subprocess.Popen(
        [sys.executable, "-m", "plantnurse"],
        env=env,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.communicate()


def request(port: int, path: str, method: str = "GET") -> tuple[int, dict[str, object]]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as exc:
        return exc.code, {}


def wait_healthy(port: int, proc: subprocess.Popen[str]) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        assert proc.poll() is None, "process exited early"
        try:
            if request(port, "/healthz")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(0.2)
    raise AssertionError("never became healthy")


def test_second_process_exits_two_while_the_lock_is_held(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    lock = data / "plantnurse.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        done = subprocess.run(
            [sys.executable, "-m", "plantnurse"],
            env=process_env(tmp_path, free_port()),
            cwd=tmp_path,
            capture_output=True,
            text=True,
            timeout=60,
        )
    finally:
        os.close(fd)
    assert done.returncode == 2
    assert f"another PlantNurse instance holds {lock}" in done.stdout


def test_sigterm_shuts_down_cleanly_with_exit_zero(tmp_path: Path) -> None:
    port = free_port()
    with run_process(process_env(tmp_path, port), tmp_path) as proc:
        wait_healthy(port, proc)
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=30) == 0
    assert (tmp_path / "data" / "plantnurse.sqlite3").exists()


def test_the_fault_hook_ends_the_scheduler_and_the_process_exits_one(tmp_path: Path) -> None:
    port = free_port()
    with run_process(process_env(tmp_path, port), tmp_path) as proc:
        wait_healthy(port, proc)
        assert request(port, "/__dev/fault/scheduler", "POST")[0] == 202
        assert proc.wait(timeout=30) == 1


def test_no_fault_hook_in_production(tmp_path: Path) -> None:
    port = free_port()
    with run_process(process_env(tmp_path, port, ENV="production"), tmp_path) as proc:
        wait_healthy(port, proc)
        assert request(port, "/__dev/fault/scheduler", "POST")[0] == 404
        proc.send_signal(signal.SIGINT)
        assert proc.wait(timeout=30) == 0
