"""Counts out of totals, before and after guards, and how they are printed (never a bare percentage).

The report shapes follow ai-routes.md 14 (`ReferenceCount`, `ReferenceReport`); `plantnurse.ai.reference`
re-exports them.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from plantnurse.ai.evaluation.grading import Grade, bucket_label
from plantnurse.domain.enums import Route

_ORDER = {route: i for i, route in enumerate(Route)}
# Routes whose answers pass guards before the household sees them: scored before and after, always both.
GUARDED_ROUTES = frozenset({Route.daily_decision, Route.diagnose, Route.chat})
CONTRADICTION_SUFFIX = "no_contradiction"
CALIBRATION_PREFIX = "calibration:"


class ReferenceCount(BaseModel):
    model_config = ConfigDict(frozen=True)

    route: Route
    check: (
        str  # for example "decision_action", "diagnose_issue_key", "calibration:diagnose:0.80-1.00"
    )
    passed: int
    total: int


class ReferenceReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    mode: Literal["replay", "live"]
    before_guards: tuple[ReferenceCount, ...]
    after_guards: tuple[ReferenceCount, ...]
    cost_micros: int  # 0 in replay mode
    blocked: tuple[str, ...] = ()  # kinds that could not run (the image sets), with the reason
    skipped: tuple[str, ...] = ()  # kinds left out of a replay because their images are not fetched
    unguarded: tuple[str, ...] = ()  # checks no guard can change: printed once
    recording_origin: str = (
        ""  # "authored", "live" or "mixed" (replay only): says what the numbers measure
    )


def _sorted(counts: dict[tuple[Route, str], list[int]]) -> tuple[ReferenceCount, ...]:
    return tuple(
        ReferenceCount(route=route, check=check, passed=p, total=t)
        for (route, check), (p, t) in sorted(
            counts.items(), key=lambda kv: (_ORDER[kv[0][0]], kv[0][1])
        )
    )


def score(
    grades: Iterable[Grade],
) -> tuple[tuple[ReferenceCount, ...], tuple[ReferenceCount, ...], tuple[str, ...]]:
    """(before, after, unguarded check names), in route then check order. Calibration buckets are counts of
    correct answers out of the answers stated in the bucket."""
    before: dict[tuple[Route, str], list[int]] = defaultdict(lambda: [0, 0])
    after: dict[tuple[Route, str], list[int]] = defaultdict(lambda: [0, 0])
    differs: set[str] = set()
    for grade in grades:
        for c in grade.checks:
            for table, value in ((before, c.before), (after, c.after)):
                table[(c.route, c.name)][1] += 1
                table[(c.route, c.name)][0] += int(value)
            if c.before != c.after:
                differs.add(c.name)
        if grade.calibration is not None:
            key = (
                grade.calibration.route,
                f"{CALIBRATION_PREFIX}{bucket_label(grade.calibration.confidence)}",
            )
            for table in (before, after):
                table[key][1] += 1
                table[key][0] += int(grade.calibration.correct)
    b, a = _sorted(before), _sorted(after)
    unguarded = tuple(sorted({c.check for c in b if c.check not in differs}))
    return b, a, unguarded


def _pair(b: ReferenceCount, a: ReferenceCount) -> str:
    label = b.check
    if label.startswith(CALIBRATION_PREFIX):
        return f"{b.route.value} confidence {label[len(CALIBRATION_PREFIX) :]}: {b.passed} of {b.total} correct"
    if label.endswith(CONTRADICTION_SUFFIX):
        return (
            f"{b.route.value} contradicts evidence: {b.total - b.passed} of {b.total} before guards, "
            f"{a.total - a.passed} of {a.total} after guards"
        )
    if a.passed == b.passed and b.route not in GUARDED_ROUTES:
        return f"{b.route.value} {label}: {b.passed} of {b.total}"
    return (
        f"{b.route.value} {label}: {b.passed} of {b.total} before guards, "
        f"{a.passed} of {a.total} after guards"
    )


def format_report(report: ReferenceReport) -> str:
    """One line per check: counts out of totals. A zero always carries its total; no percentage appears."""
    lines = [f"reference set, {report.mode} mode"]
    if report.recording_origin:
        lines.append(f"recordings: {report.recording_origin}")
        if report.recording_origin != "live":
            lines.append("authored recordings test the pipeline and the scorer, not a model")
    after = {(c.route, c.check): c for c in report.after_guards}
    for b in report.before_guards:
        lines.append(_pair(b, after[(b.route, b.check)]))
    lines += [f"blocked: {entry}" for entry in report.blocked]
    lines += [f"skipped: {entry}" for entry in report.skipped]
    if report.mode == "live":
        lines.append(f"cost: {report.cost_micros} micro-dollars")
    return "\n".join(lines) + "\n"


def totals(counts: Sequence[ReferenceCount], check: str) -> tuple[int, int]:
    """(passed, total) summed over the routes of one check name."""
    hit = [c for c in counts if c.check == check]
    return sum(c.passed for c in hit), sum(c.total for c in hit)
