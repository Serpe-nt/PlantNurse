"""Scenario Y (release item 14): the advice reference set in replay mode, no network.

T51 exposes `replay_reference_set`; it feeds the recorded answers through the real gateway, assemblers and
guards and returns counts out of totals, scored before and after guards.
"""

from __future__ import annotations

import re

from plantnurse.ai.evaluation.scoring import GUARDED_ROUTES, format_report
from plantnurse.ai.reference import replay_reference_set
from plantnurse.domain.enums import Route

COUNT = re.compile(r"\d+ of \d+")


async def test_replay_reports_counts_out_of_totals_before_and_after_guards() -> None:
    report = await replay_reference_set()
    assert report.mode == "replay" and report.cost_micros == 0
    assert report.before_guards and len(report.before_guards) == len(report.after_guards)
    for count in (*report.before_guards, *report.after_guards):
        assert isinstance(count.passed, int) and isinstance(count.total, int)
        assert (
            0 <= count.passed <= count.total and count.total > 0
        )  # a count out of a total, never bare
    after = {(c.route, c.check): c for c in report.after_guards}
    assert set(after) == {(c.route, c.check) for c in report.before_guards}

    # guards are scored separately: for each guarded route the two score lists are kept side by side
    guarded = [c for c in report.before_guards if c.route in GUARDED_ROUTES]
    assert {c.route for c in guarded} == {Route.daily_decision, Route.diagnose, Route.chat}
    assert any(
        after[(c.route, c.check)].passed != c.passed for c in guarded
    )  # the guards change something
    for c in guarded:
        assert after[(c.route, c.check)].total == c.total

    text = format_report(report)
    for line in text.splitlines():
        if "before guards" in line:
            assert len(COUNT.findall(line)) == 2 and "after guards" in line, line
    assert "daily_decision contradicts evidence:" in text and "of" in text
    assert "%" not in text  # never a bare percentage
    assert "recordings:" in text  # says what the numbers measure
    assert format_report(await replay_reference_set()) == text  # deterministic
