"""The per-plant EvaluationState (engine.md section 2) and its input hash."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from plantnurse.config import DEFAULTS
from plantnurse.domain.canonical import canonical_json, content_hash
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import (
    EstimatorOutput,
    EvaluationState,
    GuardedAdvice,
    LightSummary,
    ReadingSummary,
    WateringSummary,
)
from plantnurse.domain.enums import CareKind, ProfileSource, ReviewTrend
from plantnurse.domain.errors import NotAvailable
from plantnurse.domain.ids import PlantId
from plantnurse.domain.light_weather import Weather
from plantnurse.domain.services import Care, CareEntry, Health, Notes, Reading
from plantnurse.engine.constants import STATUS_TREND_MAX_AGE
from plantnurse.engine.guards.facts import Deps, Facts

_WATERING_KINDS = (CareKind.water, CareKind.refill, CareKind.water_change)
_WATERINGS_SHOWN = 5
_ENTRIES_CAP = (
    960  # the most care entries read to find the waterings; a plant with no more is unaffected
)


async def _recent_waterings(care: Care, plant_id: PlantId) -> list[CareEntry]:
    """The last 5 waterings, newest first. The protocol has no kind filter, so widen the read until
    5 are found or the history ends."""
    limit = 30
    while True:
        entries = await care.entries(plant_id, limit=limit)
        waterings = [e for e in entries if e.kind in _WATERING_KINDS][:_WATERINGS_SHOWN]
        if len(waterings) >= _WATERINGS_SHOWN or len(entries) < limit or limit >= _ENTRIES_CAP:
            return waterings
        limit *= 2


_TREND_FOR_HASH = (
    "_trend_for_hash"  # core-only key: the unaged trend, so a review ageing out re-decides nothing
)
_TIME_ONLY = frozenset({"hours_ago", "days_ago"})  # fields that change only because time passed


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in _TIME_ONLY}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def state_hash(core: dict[str, Any]) -> str:
    """SHA-256 of the canonical state without the guards, the date, the ages and the estimated date."""
    plain = json.loads(canonical_json({k: v for k, v in core.items() if k != "guards"}))
    plain.pop("local_date", None)
    weather = plain.get("outdoor_weather")
    if isinstance(weather, dict):
        weather.pop("local_date", None)  # the summary's own date: time passing, not a change
    plain.pop("days_since_watering", None)
    plain["status_trend"] = plain.pop(_TREND_FOR_HASH)  # the review's trend, not its aged reading
    plain.pop("humidity_need", None)  # read by chore planning only: a change re-runs no decision
    plain.get("estimate", {}).pop("ready_on", None)
    return content_hash(_strip(plain))


async def core_state(
    deps: Deps,
    facts: Facts,
    est: EstimatorOutput,
    light: LightSummary,
    heating: bool | None,
) -> dict[str, Any]:
    """Every field of EvaluationState except `guards`."""
    plant, profile, now = facts.plant, facts.profile, facts.now
    known = profile is not None and not facts.generic
    cycle_ids = {r.id for r in facts.readings}

    def summary(r: Reading) -> ReadingSummary:
        return ReadingSummary(
            check_kind=r.check_kind,
            level=r.level,
            meaning=r.meaning,
            happened_at=r.happened_at,
            hours_ago=(now - r.happened_at).total_seconds() / 3600,
            in_current_cycle=r.id in cycle_ids,
        )

    care = deps.get(Care)
    recent_readings = await care.readings(plant.id, limit=5)
    waterings = await _recent_waterings(care, plant.id)
    health = deps.get(Health)
    review = await health.latest_review(plant.id)
    trend = ReviewTrend.unclear
    if review is not None and review.payload:
        trend = ReviewTrend(review.payload.get("trend", ReviewTrend.unclear.value))
    shown_trend = (
        trend
        if review is not None and now - review.happened_at <= STATUS_TREND_MAX_AGE
        else ReviewTrend.unclear
    )
    notes = deps.opt(Notes)
    texts = tuple(n.text for n in (await notes.list(plant.id))[:5]) if notes else ()
    advisor = deps.opt(CareAdvisor)
    risks = (
        tuple(r.kind for r in await advisor.standing_risks(plant.id) if r.closed_at is None)
        if advisor
        else ()
    )
    technique = await advisor.technique_for(plant.id) if advisor else None
    weather = deps.opt(Weather)
    outdoor_weather = None
    if plant.outdoor and weather is not None:
        try:
            outdoor_weather = await weather.summary(facts.today)
        except NotAvailable:
            outdoor_weather = None
    last = facts.start
    return {
        "plant_id": plant.id,
        "local_date": facts.today,
        "plant_revision": plant.revision,
        "care_state_revision": plant.care_state_revision,
        "species_key": plant.species_key,
        "species_name": plant.species_name,
        "profile_source": profile.source if profile else ProfileSource.generic,
        "profile_reviewed": bool(profile and profile.reviewed),
        "medium": plant.medium,
        "watering_sensitivity": facts.sensitivity,
        "light_class": profile.light_class if known and profile else None,
        "sun_tolerance": profile.sun_tolerance if known and profile else None,
        "misting_helps": profile.misting_helps if known and profile else None,
        "humidity_need": profile.humidity_need if known and profile else None,
        "feeding_months": profile.feeding_months if known and profile else (),
        "dormant_now": facts.dormant,
        "status": plant.status,
        "status_trend": shown_trend,
        _TREND_FOR_HASH: trend,
        "recently_upgraded": facts.recently_upgraded,
        "new": facts.start is None,
        "calibrating": facts.completed_cycles < DEFAULTS.calibration_cycles,
        "days_since_watering": (now - last.happened_at) / timedelta(days=1) if last else None,
        "current_reading": summary(facts.readings[-1]) if facts.readings else None,
        "recent_waterings": tuple(
            WateringSummary(
                kind=e.kind,
                happened_at=e.happened_at,
                days_ago=(now - e.happened_at) / timedelta(days=1),
                approximate=e.approximate,
                origin=e.origin,
            )
            for e in waterings
        ),
        "recent_readings": tuple(summary(r) for r in recent_readings),
        "estimate": est,
        "light": light,
        "outdoor": plant.outdoor,
        "rain_exposed": plant.rain_exposed,
        "rain_in_last_24h": bool(facts.rain),
        "outdoor_weather": outdoor_weather,
        "heating_season": heating,
        "open_symptoms": tuple(s.kind for s in await health.open_symptoms(plant.id)),
        "open_issue": facts.diagnosis.content.issue_key if facts.diagnosis else None,
        "nutrient_deficiency": bool(
            facts.diagnosis and facts.diagnosis.content.nutrient_deficiency
        ),
        "standing_risks": risks,
        "technique_method": technique.method.value if technique else None,
        "amount_range_ml": (
            (technique.amount_min_ml, technique.amount_max_ml)
            if technique
            and technique.amount_min_ml is not None
            and technique.amount_max_ml is not None
            else None
        ),
        "pot_size": plant.pot_size,
        "drainage": plant.drainage,
        "notes": texts,
    }


def make_state(core: dict[str, Any], guards: GuardedAdvice) -> EvaluationState:
    shown = {name: v for name, v in core.items() if name != _TREND_FOR_HASH}
    return EvaluationState(**shown, guards=guards)
