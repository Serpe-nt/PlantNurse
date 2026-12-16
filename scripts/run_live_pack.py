#!/usr/bin/env python3
"""The live pack: measure daily_decision and chat at low and medium effort, check the caches, check every
structured route once, and print one table with the total cost from the ledger.

    uv run python scripts/run_live_pack.py --approved          # spends money: about $2 to $3
    uv run python scripts/run_live_pack.py --dry-run           # the same run on the fake client; costs nothing

For the Chief to run once, with the owner's approval, to choose the effort from data. Without --approved (and
without --dry-run) it refuses and does nothing. Every figure is a count out of a total or a mean over its calls.
Starting values (one block, marked): the ten decision cases, the five chat sessions and the call rates below.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from plantnurse.ai.evaluation.cases import ReferenceSet, load_set
from plantnurse.ai.evaluation.recordings import Recordings, load_recordings
from plantnurse.ai.evaluation.scoring import score
from plantnurse.ai.layout import Parts
from plantnurse.ai.reference import (
    DEFAULT_SET_DIR,
    ReferenceUnavailable,
    load_harness,
    require_set,
)
from plantnurse.ai.routes import ROUTES
from plantnurse.domain.ai import RouteSpec
from plantnurse.domain.enums import CachePolicy, Effort, Route

EXPECTED_COST = "about 2 to 3 US dollars"
# --- starting values (T51 brief section 3) ---------------------------------------------------------
DECISION_CASES = (  # the ten canned plant states, taken from the reference set's decision cases
    "decision-wilted-wet-mix",
    "decision-wilted-dry-mix",
    "decision-new-plant-no-history",
    "decision-reservoir-fine",
    "decision-succulent-winter-moist",
    "decision-two-pots-large-wet",
    "decision-just-watered",
    "decision-not-ready-moist",
    "decision-stale-ready-reading",
    "decision-orchid-bark-dry",
)
CHAT_SESSIONS = DECISION_CASES[:5]  # five plants, three turns each
CHAT_TURNS = ("How is it doing?", "Should I water it today?", "And what about the light?")
EFFORTS = (Effort.low, Effort.medium)
CALLS_PER_DAY = (12, 20)  # projected monthly cost at these decision calls a day
DAYS_PER_MONTH = 30
MIN_CACHEABLE_TOKENS = 512  # the system block of a cached route must reach this
# -------------------------------------------------------------------------------------------------
# The live pack is for the model-judged routes; translate has its own live test (i18n.md).
STRUCTURED = tuple(
    r for r, s in ROUTES.items() if s.output == "structured" and r is not Route.translate
)


def dollars(micros: float) -> str:
    return f"${micros / 1_000_000:.4f}"


def at_effort(effort: Effort, *routes: Route) -> dict[Route, RouteSpec]:
    return {
        r: (s.model_copy(update={"effort": effort}) if r in routes else s)
        for r, s in ROUTES.items()
    }


def mean(values: Sequence[float | int | None]) -> float:
    seen = [v for v in values if v is not None]
    return sum(seen) / len(seen) if seen else 0.0


@dataclass
class Pack:
    lines: list[str]
    cost_micros: int = 0
    failed_checks: int = 0
    checks: int = 0

    def add(self, line: str) -> None:
        self.lines.append(line)

    def check(self, passed: bool, what: str, *, measurable: bool = True) -> None:
        if not measurable:  # the fake client reports no cache usage, so nothing can be read from it
            self.add(f"cache check skipped on the fake client: {what}")
            return
        self.checks += 1
        self.add(f"cache check {'passed' if passed else 'FAILED'}: {what}")
        self.failed_checks += int(not passed)


def _harness(client: Any | None, recordings: Recordings, routes: dict[Route, RouteSpec]) -> Any:
    module = load_harness()
    return module.Harness(client, None if client is not None else recordings, routes)


async def decision_pack(
    pack: Pack, client: Any | None, ref: ReferenceSet, recordings: Recordings, effort: Effort
) -> None:
    async with _harness(client, recordings, at_effort(effort, Route.daily_decision)) as h:
        result = await h.run(ref, lambda c: c.id in DECISION_CASES)
        rows = await h.calls(Route.daily_decision)
        before, after, _ = score(result.grades)
        pack.cost_micros += result.cost_micros
    by = {(c.check): (b.passed, c.passed, c.total) for b, c in zip(before, after, strict=True)}
    got, kept, total = by["decision_action"]
    clean, clean_after, total_c = by["decision_no_contradiction"]
    per_call = mean([r.cost_micros for r in rows])
    pack.add(
        f"daily_decision at {effort.value} effort over {len(rows)} calls: "
        f"right action {got} of {total} before guards, {kept} of {total} after guards; "
        f"contradicts evidence {total_c - clean} of {total_c} before guards, {total_c - clean_after} of {total_c} after guards; "
        f"mean output tokens {mean([r.output_tokens for r in rows]):.0f}; "
        f"mean latency {mean([r.latency_ms for r in rows]):.0f} ms; cost per call {dollars(per_call)}; "
        + "; ".join(
            f"a month at {n} calls a day {dollars(per_call * n * DAYS_PER_MONTH)}"
            for n in CALLS_PER_DAY
        )
    )
    if effort is EFFORTS[0] and len(rows) >= 2:  # the second call reads the system block
        pack.check(
            rows[1].cache_read_tokens > 0,
            "the second daily_decision call read the system block",
            measurable=client is not None,
        )


async def chat_pack(
    pack: Pack, client: Any | None, ref: ReferenceSet, recordings: Recordings, effort: Effort
) -> None:
    from tests.ai.chat.conftest import ADMIN

    async with _harness(client, recordings, at_effort(effort, Route.chat)) as h:
        if client is None:  # the fake needs answers; a live run needs none
            from tests.fakes.claude_client import ok
            from tests.fakes.factories_edges import summarise_output  # noqa: F401

            h.fake.script("chat", ok("It looks fine."), repeat=True)
            h.fake.script(
                "guard_check",
                ok('{"contradicts_water_hold": false, "contradicts_feed_hold": false}'),
                repeat=True,
            )
        for case in (c for c in ref.cases if c.id in CHAT_SESSIONS):
            plant = await h.arrange(case.arrange)  # type: ignore[union-attr]
            for text in CHAT_TURNS:
                await h.rig.final(ADMIN, plant, text)
        rows = await h.calls(Route.chat)
        pack.cost_micros += await h.cost_micros()
    turns = [rows[i :: len(CHAT_TURNS)] for i in range(len(CHAT_TURNS))]
    for n, turn in enumerate(turns, start=1):
        pack.add(
            f"chat at {effort.value} effort, turn {n} of {len(CHAT_TURNS)} over {len(turn)} sessions: "
            f"mean time to first token {mean([r.ttft_ms for r in turn]):.0f} ms; "
            f"mean output tokens {mean([r.output_tokens for r in turn]):.0f}; "
            f"cost per turn {dollars(mean([r.cost_micros for r in turn]))}; "
            f"mean cache read {mean([r.cache_read_tokens for r in turn]):.0f} tokens"
        )
    if effort is EFFORTS[0]:
        first = [r for r in turns[0]]
        later = [r for t in turns[1:] for r in t]
        pack.check(
            all(r.cache_write_1h_tokens > 0 for r in first),
            "chat turn 1 wrote the 1-hour entry",
            measurable=client is not None,
        )
        pack.check(
            all(r.cache_read_tokens > 0 for r in later),
            "chat turns 2 and 3 read the cache",
            measurable=client is not None,
        )


async def structured_pack(pack: Pack, client: Any | None, recordings: Recordings) -> None:
    async with _harness(client, recordings, dict(ROUTES)) as h:
        gateway = h.gateway
        cached = [r for r, s in ROUTES.items() if s.cache_policy is not CachePolicy.none]
        for route in cached:
            tokens = await gateway.count_tokens(route, Parts(input_text="Count these tokens."))
            pack.check(
                tokens >= MIN_CACHEABLE_TOKENS,
                f"{route.value}: A and R count {tokens} tokens, at least {MIN_CACHEABLE_TOKENS}",
            )
        if client is None:
            _script_samples(h)
        valid = 0
        for route in STRUCTURED:
            result = await gateway.run(
                route, Parts(input_text=_CANNED.get(route, "Answer for a test."))
            )
            good = bool(result.ok and result.output is not None)
            valid += int(good)
            pack.add(
                f"structured route {route.value}: {'one valid object' if good else 'NO valid object'}"
            )
        pack.add(f"structured routes with one valid object: {valid} of {len(STRUCTURED)}")
        pack.cost_micros += await h.cost_micros()


_CANNED: dict[Route, str] = {
    Route.router: "Roster:\n1. Basil, ocimum basilicum, Kitchen\nText: the big one by the window",
    Route.guard_check: "Hold: water. Draft answer: Water it now.",
}


def _script_samples(h: Any) -> None:
    from tests.ai.audit.drivers import weekly_output
    from tests.fakes.claude_client import ok
    from tests.fakes.factories_edges import (
        compare_output,
        decision_output,
        diagnose_output,
        identify_output,
        rescue_output,
        species_output,
        summarise_output,
    )

    from plantnurse.domain.ai import GuardCheckOutput, RouterOutput

    samples = {
        Route.identify: identify_output(0.8, names=["Monstera deliciosa"]),
        Route.species_profile: species_output(),
        Route.diagnose: diagnose_output(),
        Route.rescue_plan: rescue_output(),
        Route.daily_decision: decision_output(),
        Route.guard_check: GuardCheckOutput(
            contradicts_water_hold=False, contradicts_feed_hold=False
        ),
        Route.router: RouterOutput(choice="ask", plant_number=None),
        Route.summarise: summarise_output(),
        Route.photo_compare: compare_output(),
        Route.weekly_review: weekly_output(),
    }
    for route in STRUCTURED:
        h.fake.script(route.value, ok(samples[route]))


async def run_pack(client: Any | None, set_dir: Path, recorded_dir: Path) -> Pack:
    require_set(set_dir)
    load_harness()
    ref, recordings = load_set(set_dir), load_recordings(recorded_dir)
    pack = Pack([f"live pack, {'live' if client is not None else 'dry-run on the fake client'}"])
    for effort in EFFORTS:
        await decision_pack(pack, client, ref, recordings, effort)
    for effort in EFFORTS:
        await chat_pack(pack, client, ref, recordings, effort)
    await structured_pack(pack, client, recordings)
    pack.add(f"cache checks failed: {pack.failed_checks} of {pack.checks}")
    pack.add(f"total cost: {dollars(pack.cost_micros)} (from the ledger of this run)")
    return pack


def _real_client() -> Any:
    from anthropic import AsyncAnthropic

    return (
        AsyncAnthropic()
    )  # reads ANTHROPIC_API_KEY from the environment; this script never prints it


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[[], Any] = _real_client,
    set_dir: Path = DEFAULT_SET_DIR,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--approved", action="store_true", help="the owner approved this spend")
    parser.add_argument("--dry-run", action="store_true", help="run end to end on the fake client")
    args = parser.parse_args(argv)
    if not (args.approved or args.dry_run):
        print(
            f"refusing to run: this spends money ({EXPECTED_COST}). Pass --approved once the owner has "
            "approved it, or --dry-run to run on the fake client.",
            file=sys.stderr,
        )
        return 2
    live = args.approved and not args.dry_run
    if live and client_factory is _real_client and not os.environ.get("ANTHROPIC_API_KEY"):
        print("refusing to run: ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    try:
        pack = asyncio.run(
            run_pack(client_factory() if live else None, set_dir, set_dir.parent / "recorded")
        )
    except ReferenceUnavailable as exc:
        print(f"refusing to run: {exc}", file=sys.stderr)
        return 2
    print("\n".join(pack.lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
