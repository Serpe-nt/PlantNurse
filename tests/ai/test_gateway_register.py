"""Acceptance 17: register(container) adds the gateway, the ledger and the ledger queries, then calls
every module of ai.wiring in sorted order."""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from plantnurse.ai import register, wiring
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.domain.ai import LedgerQueries
from tests.fakes.claude_client import FakeClaudeClient

CALLS: list[str] = []


@pytest.fixture
def wiring_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A temporary directory added to the ai.wiring package path, with a test wiring module in it."""
    CALLS.clear()
    monkeypatch.setattr(wiring, "__path__", [*wiring.__path__, str(tmp_path)])
    yield tmp_path
    for name in [n for n in sys.modules if n.startswith("plantnurse.ai.wiring.")]:
        del sys.modules[name]


def write_module(directory: Path, name: str, body: str) -> None:
    (directory / f"{name}.py").write_text(body, encoding="utf-8")


async def test_register_provides_the_three_and_calls_wiring_in_sorted_order(
    migrated_db: Settings, manual_clock: ManualClock, wiring_dir: Path
) -> None:
    body = "from tests.ai.test_gateway_register import CALLS\n\ndef register(container):\n    CALLS.append('{}')\n"
    write_module(wiring_dir, "w_second", body.format("w_second"))
    write_module(wiring_dir, "a_first", body.format("a_first"))
    write_module(wiring_dir, "m_middle", body.format("m_middle"))
    app = build_app(migrated_db, manual_clock, None, FakeClaudeClient(), packages=["plantnurse.ai"])
    try:
        c = app.container
        assert isinstance(c.get(Gateway), Gateway) and isinstance(c.get(Ledger), Ledger)
        assert isinstance(c.get(LedgerQueries), SqlLedgerQueries)
        assert CALLS == ["a_first", "m_middle", "w_second"]
    finally:
        await app.container.db.close()


async def test_a_wiring_module_without_register_fails_startup(
    migrated_db: Settings, manual_clock: ManualClock, wiring_dir: Path
) -> None:
    write_module(wiring_dir, "broken", "X = 1\n")
    with pytest.raises(Exception, match="broken"):
        build_app(migrated_db, manual_clock, None, None, packages=["plantnurse.ai"])


def test_the_package_exports_register() -> None:
    assert callable(register)
