"""Display-ready evidence lines (engine.md section 1 rule 2): household time, member names, estimates marked."""

from __future__ import annotations

from datetime import datetime

from plantnurse.domain.engine import EstimatorOutput
from plantnurse.domain.enums import CareKind, EvidenceKind, GrowingMedium
from plantnurse.domain.services import CareEntry, EnvironmentEvent, Evidence, Reading
from plantnurse.engine.constants import EVIDENCE_LEVEL_WORDS
from plantnurse.engine.guards.facts import Facts
from plantnurse.engine.guards.rules import medium_noun


def when(at: datetime, facts: Facts) -> str:
    local = at.astimezone(facts.zone)
    days = (facts.today - local.date()).days
    if days == 0:
        return f"today at {local:%H:%M}"
    if days == 1:
        return f"yesterday at {local:%H:%M}"
    return f"on {local:%a} {local.day} {local:%b} at {local:%H:%M}"


def reading_evidence(r: Reading, medium: GrowingMedium, facts: Facts) -> Evidence:
    word = EVIDENCE_LEVEL_WORDS.get(r.level.value, r.level.value.replace("_", " "))
    return Evidence(
        kind=EvidenceKind.reading,
        summary=f"{medium_noun(medium)} reported {word} {when(r.happened_at, facts)} by {facts.who(r.member_id)}",
        happened_at=r.happened_at,
        member_id=r.member_id,
        is_estimate=False,
        record_ref=f"reading:{r.id}",
    )


_VERB = {CareKind.refill: "Refilled", CareKind.water_change: "Water changed"}


def watering_evidence(e: CareEntry, facts: Facts) -> Evidence:
    verb = _VERB.get(e.kind, "Watered")
    return Evidence(
        kind=EvidenceKind.care,
        summary=f"{verb} {when(e.happened_at, facts)} by {facts.who(e.member_id)}",
        happened_at=e.happened_at,
        member_id=e.member_id,
        is_estimate=False,
        record_ref=f"care:{e.id}",
    )


def rain_evidence(e: EnvironmentEvent, facts: Facts) -> Evidence:
    amount = f"{e.amount_mm:g} mm of rain" if e.amount_mm is not None else "Rain"
    return Evidence(
        kind=EvidenceKind.rain,
        summary=f"{amount} inferred {when(e.happened_at, facts)}",
        happened_at=e.happened_at,
        member_id=None,
        is_estimate=False,
        record_ref=f"environment:{e.id}",
    )


def estimate_evidence(est: EstimatorOutput) -> Evidence | None:
    if est.ready_on is None:
        return None
    day = est.ready_on
    return Evidence(
        kind=EvidenceKind.estimate,
        summary=f"probably ready by {day:%a} {day.day} {day:%b} (estimate)",
        happened_at=None,
        member_id=None,
        is_estimate=True,
        record_ref=None,
    )
