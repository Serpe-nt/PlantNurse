"""Replay and live scoring of the advice reference set (ai-routes.md section 14, T51).

`replay_reference_set` loads the cases of `set_dir`, runs each through the real code paths (the harness of
`tests/ai/reference/harness.py`, loaded on demand so `ai/` itself imports nothing from `tests/`), grades the typed
fields and returns counts out of totals, before and after the guards. `replay` mode feeds the recordings of
`recorded/` through the fake client and makes no network call. `live` mode needs a client and is used only by
`scripts/run_live_eval.py --approved` and tests marked `live`.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any, Final, Literal

from plantnurse.ai.evaluation.cases import IdentifyCase, ReferenceSet, load_set
from plantnurse.ai.evaluation.recordings import Recordings, load_recordings, save_recordings
from plantnurse.ai.evaluation.scoring import ReferenceCount, ReferenceReport, format_report, score
from plantnurse.clock import Clock, SystemClock

__all__ = [
    "DEFAULT_IMAGE_DIR",
    "DEFAULT_SET_DIR",
    "ReferenceCount",
    "ReferenceReport",
    "ReferenceUnavailable",
    "format_report",
    "replay_reference_set",
]

# Resolved from this file, not from the working directory (src/plantnurse/ai/reference.py is three levels below
# the repository root), so the path is the same wherever the script is started.
DEFAULT_SET_DIR: Final[Path] = (
    Path(__file__).resolve().parents[3] / "tests" / "ai" / "reference" / "set"
)
# Where scripts/fetch_reference_images.py puts the photographs of the adopted manifest (git-ignored).
DEFAULT_IMAGE_DIR: Final[Path] = Path(__file__).resolve().parents[3] / "data" / "reference_images"
NOT_FETCHED = "reference images not fetched (run scripts/fetch_reference_images.py)"
NEEDS_REPOSITORY = (
    "the reference set and its harness live in the repository's tests/ folder: run from the repository root "
    "with PYTHONPATH=. (an installed package does not carry them)"
)


class ReferenceUnavailable(RuntimeError):
    """The reference set or its harness cannot be found; the message says what to do."""


def require_set(set_dir: Path) -> None:
    if not (set_dir / "decision.json").is_file():
        raise ReferenceUnavailable(f"no reference set at {set_dir}: {NEEDS_REPOSITORY}")


def load_harness() -> Any:
    """The test harness module, imported on demand (ai/ itself imports nothing from tests/ at load time)."""
    try:
        return importlib.import_module("tests.ai.reference.harness")
    except (
        ImportError
    ) as exc:  # ModuleNotFoundError for tests, or one of the harness's own test imports
        raise ReferenceUnavailable(
            f"cannot import the reference harness ({exc}): {NEEDS_REPOSITORY}"
        ) from exc


async def replay_reference_set(
    set_dir: Path = DEFAULT_SET_DIR,
    *,
    mode: Literal["replay", "live"] = "replay",
    client: Any | None = None,
    recordings_dir: Path | None = None,
    record_to: Path | None = None,
    only_kinds: frozenset[str] | None = None,
    clock: Clock | None = None,
    image_dir: Path = DEFAULT_IMAGE_DIR,
) -> ReferenceReport:
    """Counts per route and check. `recordings_dir` defaults to `recorded/` next to `set_dir`; in live mode
    `record_to` receives the answers (one file per case kind). `only_kinds` limits the run to those kinds."""
    if mode == "live" and client is None:
        raise ValueError("live mode needs a client")
    require_set(set_dir)
    ref = load_set(set_dir)
    recordings: Recordings | None = None
    if mode == "replay":
        recordings = load_recordings(recordings_dir or set_dir.parent / "recorded")
    skipped: tuple[str, ...] = ()
    left_out: frozenset[str] = frozenset()
    wanted = [
        c
        for c in ref.cases
        if isinstance(c, IdentifyCase) and (only_kinds is None or "identify" in only_kinds)
    ]
    absent = [c for c in wanted if not all((image_dir / f).is_file() for f in c.image_files)]
    if absent and mode == "live":  # before any money is spent
        raise ReferenceUnavailable(
            f"{len(absent)} of {len(wanted)} identification images are missing from {image_dir}: {NOT_FETCHED}"
        )
    if absent:  # replay never depends on the downloaded images: say so and go on
        skipped = (f"{NOT_FETCHED}; identify cases not run: {len(wanted)}",)
        left_out = frozenset({"identify"})
    result = await _run(
        ref, client if mode == "live" else None, recordings, only_kinds, left_out, image_dir
    )
    before, after, unguarded = score(result.grades)
    if mode == "live" and record_to is not None:
        for kind in sorted(set(result.kinds.values())):
            answers = {c: a for c, a in result.answers.items() if result.kinds[c] == kind}
            save_recordings(
                record_to,
                kind,
                answers,
                origin="live",
                recorded_on=(clock or SystemClock()).now().date().isoformat(),
            )
    return ReferenceReport(
        mode=mode,
        before_guards=before,
        after_guards=after,
        cost_micros=result.cost_micros if mode == "live" else 0,
        blocked=tuple(f"{kind} ({why})" for kind, why in sorted(ref.blocked.items())),
        skipped=skipped,
        unguarded=unguarded,
        recording_origin="" if recordings is None else recordings.origin,
    )


async def _run(
    ref: ReferenceSet,
    client: Any | None,
    recordings: Recordings | None,
    only_kinds: frozenset[str] | None,
    left_out: frozenset[str],
    image_dir: Path,
) -> Any:
    harness = load_harness()
    async with harness.Harness(client, recordings, image_dir=image_dir) as h:
        return await h.run(
            ref,
            lambda c: c.kind not in left_out and (only_kinds is None or c.kind in only_kinds),
        )
