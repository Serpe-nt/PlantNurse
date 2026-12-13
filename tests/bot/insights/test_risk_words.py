"""Every standing risk kind has a word in the Health report."""

from __future__ import annotations

from datetime import UTC, datetime

from plantnurse.bot.insights.health_report import RISK_WORD, report_lines
from plantnurse.domain.care_advisor import MonthlyReport, ReportRisk
from plantnurse.domain.enums import StandingRiskKind
from plantnurse.domain.ids import PlantId, RiskId


def test_risk_word_covers_every_kind() -> None:
    assert set(RISK_WORD) == set(StandingRiskKind)


def test_report_lines_render_an_outgrown_pot_risk() -> None:
    at = datetime(2026, 12, 1, tzinfo=UTC)
    risk = ReportRisk(
        risk_id=RiskId(1), plant_id=PlantId(1), kind=StandingRiskKind.outgrown_pot, at=at
    )
    report = MonthlyReport(
        month="2026-11",
        built_at=at,
        plants=(),
        status_changes=(),
        risks_opened=(risk,),
        risks_closed=(),
        done_on_time=0,
        done_late=0,
        skipped=0,
        headline="November.",
    )
    lines, _page, _pages = report_lines(report, {}, 0)
    assert "Opened: 1 (outgrown its pot)" in lines
