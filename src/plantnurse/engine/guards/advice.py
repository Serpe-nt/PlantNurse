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
    Language,
    ProfileSource,
    ReadingMeaning,
    UnavailableReason,
)
from plantnurse.domain.nudges import NudgeStore, UrgentAlertContent
from plantnurse.domain.services import Evidence
from plantnurse.engine.estimator.service import EstimatorService
from plantnurse.engine.guards import wording
from plantnurse.engine.guards.copy import COPY
from plantnurse.engine.guards.facts import Deps, Facts
from plantnurse.engine.guards.rules import (
    G_RAIN,
    WaterInputs,
    WaterVerdict,
    check_kind_for,
    feed_verdict,
    water_verdict,
)
from plantnurse.i18n import fmt_number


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


def _alert_summary(content: UrgentAlertContent, lang: Language) -> str:
    payload = content.payload

    def num(name: str) -> str:
        return fmt_number(lang, getattr(payload, name, 0), None)

    match payload.kind.value:
        case "frost":
            return COPY.t(lang, "alert.frost", value=num("forecast_min_c"))
        case "heat":
            return COPY.t(lang, "alert.heat", value=num("max_temp_c"))
        case "gust":
            return COPY.t(lang, "alert.gust", value=num("max_gust_ms"))
        case "overdue_trouble":
            return COPY.t(lang, "alert.overdue_trouble")
        case _:
            return COPY.t(lang, "alert.pests_nearby")


def reading_decides(facts: Facts, action: DecisionAction) -> bool:
    """The newest fact of the cycle is a reading that says ready and the advice is to water.

    The estimate was projected before that reading (a reading belongs to the cycle only if it came after
    its watering), so beside "water now" its date would contradict it: the next day is today and the
    estimate is left out of the evidence.
    """
    if action is not DecisionAction.water or facts.plant.medium is GrowingMedium.water_culture:
        return False
    return bool(facts.readings) and facts.readings[-1].meaning is ReadingMeaning.ready


def _next_on(
    facts: Facts, est: EstimatorOutput, action: DecisionAction, today: date
) -> date | None:
    if action is DecisionAction.check_first or reading_decides(facts, action):
        return today
    if facts.plant.medium is GrowingMedium.water_culture:
        return (
            max(local_date(facts.start.happened_at, facts.zone) + timedelta(days=7), today)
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
    lang: Language = Language.en,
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
        facts_ev.append(wording.reading_evidence(current, plant.medium, facts, lang))
    if facts.start is not None:
        facts_ev.append(wording.watering_evidence(facts.start, facts, lang))
    holds: list[Hold] = []
    reason_text = verdict.text(lang)
    if verdict.guard is not None and reason_text is not None:
        why: list[Evidence] = []
        if verdict.blocker is not None:
            why.append(wording.reading_evidence(verdict.blocker, plant.medium, facts, lang))
        elif verdict.watering_blocks is not None:
            why.append(wording.watering_evidence(verdict.watering_blocks, facts, lang))
        elif verdict.guard == G_RAIN:  # rain says nothing about a missing or stale check
            why.append(
                wording.rain_evidence(max(facts.rain, key=lambda e: e.happened_at), facts, lang)
            )
        reason = (
            COPY.t(lang, "hold.with_evidence", reason=reason_text, evidence=why[0].summary)
            if why
            else reason_text
        )
        holds.append(Hold(kind="water", reason=reason, evidence=tuple(why)))
    feed = feed_verdict(
        medium=plant.medium,
        status=plant.status,
        dormant=facts.dormant,
        diagnosis=facts.diagnosis,
        dark=facts.today.month in await EstimatorService(deps).dark_months(),
    )
    feed_reason = feed.text(lang)
    if feed.advice is FeedAdvice.held and feed_reason is not None:
        holds.append(Hold(kind="feed", reason=feed_reason, evidence=()))
    estimates = [
        e
        for e in (wording.estimate_evidence(est, lang, medium=plant.medium, today=facts.today),)
        if e is not None and not reading_decides(facts, action)
    ]
    alerts: list[AdviceAlert] = []
    nudges = deps.opt(NudgeStore)
    if nudges is not None:
        for nudge in await nudges.open_alerts(facts.today, plant.id):
            if isinstance(nudge.content, UrgentAlertContent):
                alerts.append(
                    AdviceAlert(kind="urgent", summary=_alert_summary(nudge.content, lang))
                )
    technique: str | None = None
    amount_range: tuple[int, int] | None = None
    advisor = deps.opt(CareAdvisor)
    if advisor is not None:
        pest = await advisor.active_pest_protocol(plant.id, lang=lang)
        if pest is not None:
            alerts.append(AdviceAlert(kind="pest", summary=pest.text))
        tech = await advisor.technique_for(plant.id, lang=lang)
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
