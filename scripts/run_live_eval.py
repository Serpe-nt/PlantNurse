#!/usr/bin/env python3
"""Run the advice reference set against the real model and print counts out of totals and the cost.

    uv run python scripts/run_live_eval.py --approved          # spends money: about $4 to $6 for the full set
    uv run python scripts/run_live_eval.py --dry-run           # the same run on the fake client; costs nothing

For the Chief, with the owner's approval, whenever a prompt or a model changes. Without --approved (and
without --dry-run) it refuses and does nothing. New recordings go to a dated folder under data/reference_runs/
and never over the committed ones in tests/ai/reference/recorded/. The cost is the sum of the ledger of this run.
Identification cases stay blocked until the owner has decided on an image licence (tests/ai/reference/images).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from plantnurse.ai.evaluation.scoring import ReferenceReport, format_report
from plantnurse.ai.reference import (
    DEFAULT_IMAGE_DIR,
    DEFAULT_SET_DIR,
    ReferenceUnavailable,
    replay_reference_set,
)

RUNS = Path("data/reference_runs")  # git-ignored
EXPECTED_COST = "about 4 to 6 US dollars for the full set"


def dollars(micros: int) -> str:
    return f"${micros / 1_000_000:.4f}"


def render(report: ReferenceReport, note: str) -> str:
    return f"{format_report(report)}cost: {dollars(report.cost_micros)} ({note})\n"


def _real_client() -> Any:
    from anthropic import AsyncAnthropic

    return (
        AsyncAnthropic()
    )  # reads ANTHROPIC_API_KEY from the environment; this script never prints it


def _main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[[], Any] = _real_client,
    today: Callable[[], str] = lambda: datetime.now(UTC).date().isoformat(),
    set_dir: Path = DEFAULT_SET_DIR,
    image_dir: Path = DEFAULT_IMAGE_DIR,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--approved", action="store_true", help="the owner approved this spend")
    parser.add_argument("--dry-run", action="store_true", help="run end to end on the fake client")
    parser.add_argument("--kinds", default=None, help="comma-separated case kinds (default: all)")
    parser.add_argument("--out", type=Path, default=None, help="folder for the new recordings")
    args = parser.parse_args(argv)
    kinds = None if args.kinds is None else frozenset(args.kinds.split(","))
    if args.dry_run:
        report = asyncio.run(replay_reference_set(set_dir, only_kinds=kinds, image_dir=image_dir))
        print(render(report, "dry run on the fake client: nothing spent, nothing written"), end="")
        return 0
    if not args.approved:
        print(
            f"refusing to run: this spends money ({EXPECTED_COST}). Pass --approved once the owner has "
            "approved it, or --dry-run to run on the fake client.",
            file=sys.stderr,
        )
        return 2
    out = args.out or RUNS / today()
    if out.exists():
        print(f"refusing to run: {out} exists; recordings are never written over", file=sys.stderr)
        return 2
    if client_factory is _real_client and not os.environ.get("ANTHROPIC_API_KEY"):
        print("refusing to run: ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    report = asyncio.run(
        replay_reference_set(
            set_dir,
            mode="live",
            client=client_factory(),
            record_to=out / "recorded",
            only_kinds=kinds,
            image_dir=image_dir,
        )
    )
    print(render(report, "from the ledger of this run"), end="")
    print(f"recordings written to {out / 'recorded'}")
    return 0


def main(argv: Sequence[str] | None = None, **kwargs: Any) -> int:
    try:
        return _main(argv, **kwargs)
    except ReferenceUnavailable as exc:
        print(f"refusing to run: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
