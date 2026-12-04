"""Recorded model answers of the reference set: one JSON file per case kind in `recorded/`.

`{"origin": "authored" | "live", "recorded_on": "YYYY-MM-DD", "answers": {"<case id>": {"<route>": <answer>}}}`.
An answer is the route's typed output as a JSON object, or a string for chat text. `authored` means a person
wrote it to exercise the pipeline and the scorer: it says nothing about how a model answers. Only
`scripts/run_live_eval.py --approved` writes `live` recordings, and only into a dated folder.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

type Answers = Mapping[str, Any]  # route -> typed output object or text


@dataclass(frozen=True)
class Recordings:
    by_case: Mapping[str, Answers] = field(default_factory=dict)
    origins: frozenset[str] = frozenset()  # the "origin" values found across the files

    def of(self, case_id: str) -> Answers:
        if case_id not in self.by_case:
            raise KeyError(f"no recording for case {case_id}")
        return self.by_case[case_id]

    @property
    def origin(self) -> str:
        """ "authored", "live" or "mixed"; "" when there are no recordings."""
        return (
            ""
            if not self.origins
            else (next(iter(self.origins)) if len(self.origins) == 1 else "mixed")
        )


def load_recordings(directory: Path) -> Recordings:
    by_case: dict[str, Answers] = {}
    origins: set[str] = set()
    for path in sorted(directory.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        origins.add(str(raw["origin"]))
        for case_id, answers in raw["answers"].items():
            if case_id in by_case:
                raise ValueError(f"case {case_id} is recorded twice")
            by_case[case_id] = answers
    return Recordings(by_case, frozenset(origins))


def save_recordings(
    directory: Path,
    kind: str,
    answers: Mapping[str, Answers],
    *,
    origin: Literal["authored", "live"],
    recorded_on: str,
) -> Path:
    """One file for `kind`, written deterministically (sorted keys, two-space indent, trailing newline)."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{kind}.json"
    body = {"origin": origin, "recorded_on": recorded_on, "answers": dict(sorted(answers.items()))}
    path.write_text(
        json.dumps(body, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path
