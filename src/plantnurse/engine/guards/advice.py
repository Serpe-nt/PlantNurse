"""guarded_advice: what may be advised now, with the evidence kept apart from the estimates."""

from __future__ import annotations

from datetime import date, timedelta

from plantnurse.clock import local_date
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import (
    AdviceAlert,
    Decision,
    EstimatorOutput,
    GuardedAdvice,
    Hold,
    LightSummary,
)
from plantnurse.domain.enums import (
    DecisionAction,
    EstimateFlag,
    FeedAdvice,
    GrowingMedium,
    HeightSource,
    ProfileSource,
    UnavailableReason,
)
from plantnurse.domain.nudges import NudgeStore, UrgentAlertContent
from plantnurse.domain.services import Evidence
from plantnurse.engine.guards import wording
from plantnurse.engine.guards.facts import Deps, Facts
from plantnurse.engine.guards.rules import (
    WaterInputs,
    WaterVerdict,
    check_kind_for,
    feed_verdict,
    water_verdict,
)


def _flags(facts: Facts, est: EstimatorOutput, light: LightSummary) -> tuple[EstimateFlag, ...]:
    plant, profile = facts.plant, facts.profile
    flags: list[EstimateFlag] = []
    if plant.species_key is None:
        flags.append(EstimateFlag.unknown_species)
    if facts.generic:
        flags.append(EstimateFlag.generic_profile)
    elif profile is not None and not profile.reviewed and profile.source is not ProfileSource.seed:
        flags.append(EstimateFlag.unreviewed_profile)
    if plant.placement is not None and plant.placement.height_source is HeightSource.default:
        flags.append(EstimateFlag.height_default)
    if facts.start is None:
        flags.append(EstimateFlag.no_cycle_yet)
    if est.ready_on is not None:
        flags.append(EstimateFlag.estimator_date)
    if light.band is None and light.unavailable_reason not in (None, UnavailableReason.outdoor):
        flags.append(EstimateFlag.light_unavailable)
    return tuple(flags)


def _alert_summary(content: UrgentAlertContent) -> str:
    payload = content.payload
    match payload.kind.value:
        case "frost":
            return f"Frost alert: forecast low {getattr(payload, 'forecast_min_c', 0):g} C."
        case "heat":
            return f"Heat alert: up to {getattr(payload, 'max_temp_c', 0):g} C."
        case "gust":
            return f"Wind alert: gusts up to {getattr(payload, 'max_gust_ms', 0):g} m/s."
        case "overdue_trouble":
            return "A plant in trouble has a care task two days overdue."
        case _:
            return "Pests were found on a plant nearby: inspect this one."


def _next_on(
    facts: Facts, est: EstimatorOutput, action: DecisionAction, today: date
) -> date | None:
    if action is DecisionAction.check_first:
        return today
    if facts.plant.medium is GrowingMedium.water_culture:
        return (
            local_date(facts.start.happened_at, facts.zone) + timedelta(days=7)
            if facts.start
            else today
        )
    due = max(est.ready_on, today) if est.ready_on is not None else today
    return (
        due
        if action in (DecisionAction.water, DecisionAction.alert)
        else max(due, today + timedelta(days=1))
    )


async def build_advice(
    deps: Deps,
    facts: Facts,
    est: EstimatorOutput,
    light: LightSummary,
    decision: Decision | None,
) -> tuple[GuardedAdvice, WaterVerdict]:
    plant = facts.plant
    verdict = water_verdict(
        WaterInputs(
            now=facts.now,
            medium=plant.medium,
            status=plant.status,
            start=facts.start,
            readings=facts.readings,
            completed_cycles=facts.completed_cycles,
            recently_upgraded=facts.recently_upgraded,
            rain_blocks=bool(facts.rain),
        )
    )
    action = (
        DecisionAction.alert
        if decision and decision.action is DecisionAction.alert
        else verdict.action
    )
    current = facts.readings[-1] if facts.readings else None
    facts_ev: list[Evidence] = []
    if current is not None:
        facts_ev.append(wording.reading_evidence(current, plant.medium, facts))
    if facts.start is not None:
        facts_ev.append(wording.watering_evidence(facts.start, facts))
    holds: list[Hold] = []
    if verdict.guard is not None and verdict.reason is not None:
        why: list[Evidence] = []
        if verdict.blocker is not None:
            why.append(wording.reading_evidence(verdict.blocker, plant.medium, facts))
        elif verdict.watering_blocks is not None:
            why.append(wording.watering_evidence(verdict.watering_blocks, facts))
        elif facts.rain:
            why.append(wording.rain_evidence(facts.rain[-1], facts))
        reason = f"{verdict.reason} ({why[0].summary})" if why else verdict.reason
        holds.append(Hold(kind="water", reason=reason, evidence=tuple(why)))
    feed = feed_verdict(
        medium=plant.medium, status=plant.status, dormant=facts.dormant, diagnosis=facts.diagnosis
    )
    if feed.advice is FeedAdvice.held and feed.reason is not None:
        holds.append(Hold(kind="feed", reason=feed.reason, evidence=()))
    estimates = [e for e in (wording.estimate_evidence(est),) if e is not None]
    alerts: list[AdviceAlert] = []
    nudges = deps.opt(NudgeStore)
    if nudges is not None:
        for nudge in await nudges.open_alerts(facts.today, plant.id):
            if isinstance(nudge.content, UrgentAlertContent):
                alerts.append(AdviceAlert(kind="urgent", summary=_alert_summary(nudge.content)))
    technique: str | None = None
    amount_range: tuple[int, int] | None = None
    advisor = deps.opt(CareAdvisor)
    if advisor is not None:
        pest = await advisor.active_pest_protocol(plant.id)
        if pest is not None:
            alerts.append(AdviceAlert(kind="pest", summary=pest.text))
        tech = await advisor.technique_for(plant.id)
        technique = tech.text
        if tech.amount_min_ml is not None and tech.amount_max_ml is not None:
            amount_range = (tech.amount_min_ml, tech.amount_max_ml)
    advice = GuardedAdvice(
        plant_id=plant.id,
        computed_at=facts.now,
        plant_revision=plant.revision,
        care_state_revision=plant.care_state_revision,
        action=action,
        next_on=_next_on(facts, est, action, facts.today),
        amount_ml=decision.amount_ml if decision and action is DecisionAction.water else None,
        amount_range_ml=amount_range,
        technique=technique,
        check_kind=(
            check_kind_for(plant.medium, facts.sensitivity)
            if action is DecisionAction.check_first
            else None
        ),
        feed=feed.advice,
        holds=tuple(holds),
        evidence=tuple(facts_ev),
        estimates=tuple(estimates),
        estimate_flags=_flags(facts, est, light),
        alerts=tuple(alerts),
        decision_id=decision.id if decision else None,
        decision_source=decision.source if decision else None,
    )
    return advice, verdict
