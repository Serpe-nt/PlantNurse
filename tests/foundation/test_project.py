from __future__ import annotations

import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
needs_make = pytest.mark.skipif(shutil.which("make") is None, reason="make is not installed")


def run(*cmd: str) -> subprocess.CompletedProcess[str]:
    # make exports command-line variables: a PKG from an outer `make check-scope` must not leak in
    outer = {"PKG", "MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES"}
    env = {k: v for k, v in os.environ.items() if k not in outer}
    return subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)


@needs_make
@pytest.mark.parametrize("args", [[], ["PKG="], ["PKG=nonexistent_pkg"], ["PKG=bad/name"]])
def test_check_scope_without_a_valid_package_prints_usage(args: list[str]) -> None:
    done = run("make", "check-scope", *args)
    assert done.returncode != 0
    assert "usage: make check-scope PKG=<package>" in done.stdout + done.stderr


@needs_make
def test_check_web_succeeds_without_a_webapp() -> None:
    if (ROOT / "webapp").exists():
        pytest.skip("webapp exists")
    done = run("make", "check-web")
    assert done.returncode == 0 and "no webapp yet" in done.stdout


@needs_make
def test_run_refuses_outside_dev_is_the_dev_only_flag() -> None:
    assert "--dev-only" in (ROOT / "Makefile").read_text()


def test_secrets_and_local_data_are_ignored() -> None:
    done = run("git", "check-ignore", ".env", "data/", "claude.zip")
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == [".env", "data/", "claude.zip"]
    assert run("git", "check-ignore", ".env.example").returncode == 1


def test_every_dependency_is_pinned_exactly() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    pins = [*project["project"]["dependencies"], *project["dependency-groups"]["dev"]]
    assert pins and all("==" in pin for pin in pins)
    names = {pin.split("==")[0].split("[")[0] for pin in pins}
    required = {
        "aiogram", "anthropic", "sqlalchemy", "aiosqlite", "alembic", "pydantic", "pydantic-settings",
        "fastapi", "uvicorn", "httpx", "pvlib", "numpy", "pandas", "matplotlib", "pillow", "rapidfuzz",
        "tzdata", "pytest", "pytest-asyncio", "time-machine", "hypothesis", "pytest-socket", "respx",
        "syrupy", "ruff", "mypy",
    }  # fmt: skip
    assert required <= names
    assert project["project"]["requires-python"].startswith(">=3.13")
    assert (ROOT / "uv.lock").exists()
