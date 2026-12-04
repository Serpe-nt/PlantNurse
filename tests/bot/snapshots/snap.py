"""Text snapshots: compare with the file under data/; UPDATE_SNAPSHOTS=1 rewrites them."""

from __future__ import annotations

import difflib
import os
from pathlib import Path

DATA = Path(__file__).parent / "data"


def check(name: str, actual: str) -> None:
    path = DATA / f"{name}.txt"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8")
        return
    assert path.exists(), f"no snapshot {path.name}: run with UPDATE_SNAPSHOTS=1 and review it"
    expected = path.read_text(encoding="utf-8")
    if actual != expected:
        diff = difflib.unified_diff(
            expected.splitlines(), actual.splitlines(), "snapshot", "actual", lineterm="", n=1
        )
        shown = "\n".join(list(diff)[:40])
        raise AssertionError(
            f"snapshot {path.name} differs (UPDATE_SNAPSHOTS=1 to accept):\n{shown}"
        )
