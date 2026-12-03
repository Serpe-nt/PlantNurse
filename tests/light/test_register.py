"""Criterion 21: register() registers nothing and only discovers light.integration."""

from __future__ import annotations

import importlib
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest

import plantnurse.light as light

_MISSING = object()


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
    # The stub path goes first, so it wins whether or not the real package exists; the real
    # module, if another test cached it, is set aside and put back afterwards.
    monkeypatch.setattr(light, "__path__", [str(tmp_path), *light.__path__])
    cached = sys.modules.pop(light.INTEGRATION, None)
    attr = light.__dict__.get("integration", _MISSING)
    importlib.invalidate_caches()
    sentinel = Recorder()
    try:
        light.register(sentinel)  # type: ignore[arg-type]
        stub = sys.modules[light.INTEGRATION]
        assert Path(stub.__file__ or "").parent == pkg
        assert stub.calls == [sentinel]
    finally:
        sys.modules.pop(light.INTEGRATION, None)
        if cached is not None:
            sys.modules[light.INTEGRATION] = cached
        if attr is _MISSING:
            light.__dict__.pop("integration", None)
        else:
            light.__dict__["integration"] = attr
        monkeypatch.undo()
        importlib.invalidate_caches()
