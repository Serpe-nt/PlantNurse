"""Criterion 21: register() registers nothing and only discovers light.integration."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

import plantnurse.light as light


class Recorder:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"light.register touched the container: {name}")


def test_without_integration_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda n, *a: None if n == light.INTEGRATION else real(n, *a)
    )
    light.register(Recorder())  # type: ignore[arg-type]


def test_with_integration_stub_calls_its_register(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pkg = tmp_path / "integration"
    pkg.mkdir()
    (pkg / "__init__.py").write_text(
        "calls = []\n\ndef register(container):\n    calls.append(container)\n"
    )
    monkeypatch.setattr(light, "__path__", [*light.__path__, str(tmp_path)])
    monkeypatch.delitem(sys.modules, light.INTEGRATION, raising=False)
    sentinel = Recorder()
    try:
        light.register(sentinel)  # type: ignore[arg-type]
        assert sys.modules[light.INTEGRATION].calls == [sentinel]
    finally:
        sys.modules.pop(light.INTEGRATION, None)
        monkeypatch.undo()
        importlib.invalidate_caches()
