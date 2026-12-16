"""Scripted worlds for the insights tests: best-spot advice, monthly reports, ledger calls."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from plantnurse.domain.ai import AiCallRecord, AttemptUsage
from plantnurse.domain.care_advisor import (
    BestSpotAdvice,
    MonthlyReport,
    ReportPlant,
    ReportRisk,
    SpotOption,
    SpotPlace,
    SteppedMove,
)
from plantnurse.domain.enums import (
    BestSpotOutcome,
    Effort,
    Language,
    LightBand,
    PlantStatus,
    ReportTrend,
    Route,
    StandingRiskKind,
    UnavailableReason,
)
from plantnurse.domain.ids import PlantId, RiskId, RoomId
from tests.bot.conftest import Harness


def place(
    words: str,
    band: LightBand | None = LightBand.good,
    dli: float = 12.0,
    *,
    scorch: bool = False,
) -> SpotPlace:
    return SpotPlace(
        room_id=RoomId(1),
        x_m=1.0,
        y_m=1.0,
        height_m=0.8,
        window_id=None,
        words=words,
        band=band,
        growing_season_dli=dli,
        scorch=scorch,
    )


def advice(
    plant_id: int,
    outcome: BestSpotOutcome,
    text: str,
    spots: tuple[SpotOption, ...] = (),
    *,
    warning: str | None = None,
    reason: UnavailableReason | None = None,
    band: LightBand | None = LightBand.low,
) -> BestSpotAdvice:
    return BestSpotAdvice(
        plant_id=PlantId(plant_id),
        outcome=outcome,
        key=f"spot.{outcome.value}",
        text=text,
        current_band=band,
        current_dli=4.2,
        spots=spots,
        scorch_warning=warning,
        unavailable_reason=reason,
    )


def script_best_spot(h: Harness, answer: BestSpotAdvice) -> None:
    async def best_spot(plant_id: PlantId, *, lang: Language = Language.en) -> BestSpotAdvice:
        return answer

    h.world.advisor.best_spot = best_spot  # type: ignore[method-assign]


def stepped(first: SpotPlace) -> SteppedMove:
    return SteppedMove(first=first, days=7, text="First 7 days here, then the final spot.")


def report(h: Harness, month: str = "2026-11") -> MonthlyReport:
    ids = h.ids
    return MonthlyReport(
        month=month,
        built_at=h.clock.now(),
        plants=(
            ReportPlant(
                plant_id=PlantId(ids["monstera"]),
                name="Monstera",
                trend=ReportTrend.recovering,
                status_start=PlantStatus.stressed,
                status_end=PlantStatus.healthy,
                declining_two_months=False,
            ),
            ReportPlant(
                plant_id=PlantId(ids["fern"]),
                name="Fern",
                trend=ReportTrend.declining,
                status_start=PlantStatus.stressed,
                status_end=PlantStatus.critical,
                declining_two_months=True,
            ),
            ReportPlant(
                plant_id=PlantId(ids["aloe"]),
                name="Aloe",
                trend=ReportTrend.stable,
                status_start=PlantStatus.healthy,
                status_end=PlantStatus.healthy,
                declining_two_months=False,
            ),
        ),
        status_changes=(),
        risks_opened=(
            ReportRisk(
                risk_id=RiskId(1),
                plant_id=PlantId(ids["fern"]),
                kind=StandingRiskKind.no_drainage,
                at=h.clock.now(),
            ),
        ),
        risks_closed=(),
        done_on_time=14,
        done_late=3,
        skipped=2,
        headline="November: 1 recovering, 1 stable, 1 declining.",
    )


def script_report(h: Harness, built: MonthlyReport | None, *, seen: set[int] | None = None) -> None:
    """The advisor fake answers with this report; `seen` holds the members who opened it."""
    opened: set[int] = seen if seen is not None else set()
    advisor = h.world.advisor

    async def latest_report(*, lang: Language = Language.en) -> MonthlyReport | None:
        return built

    async def report_unseen(member_id: Any) -> bool:
        return built is not None and int(member_id) not in opened

    async def mark_seen(member_id: Any) -> None:
        opened.add(int(member_id))

    advisor.latest_report = latest_report  # type: ignore[method-assign]
    advisor.report_unseen = report_unseen  # type: ignore[method-assign]
    advisor.mark_seen = mark_seen  # type: ignore[method-assign]


async def record_call(
    h: Harness,
    route: Route,
    *,
    at: datetime | None = None,
    model: str = "claude-sonnet-5-5",
    input_tokens: int = 700,
    cache_read: int = 300,
    output_tokens: int = 100,
    plant_id: int | None = None,
) -> None:
    await h.ai.arrange.record_call(
        AiCallRecord(
            route=route,
            requested_model=model,
            served_model=model,
            effort=Effort.low,
            prompt_version_shared="1",
            prompt_version_route="1",
            attempts=(
                AttemptUsage(
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cache_read_tokens=cache_read,
                ),
            ),
            plant_id=PlantId(plant_id) if plant_id else None,
            started_at=at or h.clock.now() - timedelta(hours=1),
        )
    )
