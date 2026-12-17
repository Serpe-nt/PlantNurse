"""Display-ready evidence lines (engine.md section 1 rule 2): household time, member names, estimates marked."""

from __future__ import annotations

from datetime import date, datetime

from plantnurse.domain.engine import EstimatorOutput
from plantnurse.domain.enums import CareKind, EvidenceKind, GrowingMedium, Language
from plantnurse.domain.ids import MemberId
from plantnurse.domain.services import CareEntry, EnvironmentEvent, Evidence, Reading
from plantnurse.engine.guards.copy import COPY
from plantnurse.engine.guards.facts import Facts
from plantnurse.engine.guards.rules import medium_noun
from plantnurse.i18n import fmt_date, fmt_number, labelled_estimate

_FEMININE = frozenset({GrowingMedium.bark})  # grammatical gender of the medium's noun (uk)


def who(facts: Facts, member_id: MemberId | None, lang: Language) -> str:
    name = facts.names.get(member_id) if member_id is not None else None
    return name if name is not None else COPY.t(lang, "who.someone")


def when(at: datetime, facts: Facts, lang: Language = Language.en) -> str:
    local = at.astimezone(facts.zone)
    time = f"{local:%H:%M}"
    days = (facts.today - local.date()).days
    if days == 0:
        return COPY.t(lang, "when.today", time=time)
    if days == 1:
        return COPY.t(lang, "when.yesterday", time=time)
    return COPY.t(lang, "when.date", day=fmt_date(lang, local.date()), time=time)


def reading_evidence(
    r: Reading, medium: GrowingMedium, facts: Facts, lang: Language = Language.en
) -> Evidence:
    gender = "f" if medium in _FEMININE else "m"
    word = COPY.t(lang, f"level.{r.level.value}.{gender}")
    summary = COPY.t(
        lang,
        "reading",
        noun=medium_noun(medium, lang),
        word=word,
        when=when(r.happened_at, facts, lang),
        who=who(facts, r.member_id, lang),
    )
    return Evidence(
        kind=EvidenceKind.reading,
        summary=summary,
        happened_at=r.happened_at,
        member_id=r.member_id,
        is_estimate=False,
        record_ref=f"reading:{r.id}",
    )


_VERB = {CareKind.refill: "care.refill", CareKind.water_change: "care.water_change"}


def watering_evidence(e: CareEntry, facts: Facts, lang: Language = Language.en) -> Evidence:
    key = _VERB.get(e.kind, "care.water")
    return Evidence(
        kind=EvidenceKind.care,
        summary=COPY.t(
            lang, key, when=when(e.happened_at, facts, lang), who=who(facts, e.member_id, lang)
        ),
        happened_at=e.happened_at,
        member_id=e.member_id,
        is_estimate=False,
        record_ref=f"care:{e.id}",
    )


def rain_evidence(e: EnvironmentEvent, facts: Facts, lang: Language = Language.en) -> Evidence:
    at = when(e.happened_at, facts, lang)
    summary = (
        COPY.t(lang, "rain.amount", amount=fmt_number(lang, e.amount_mm, None), when=at)
        if e.amount_mm is not None
        else COPY.t(lang, "rain.some", when=at)
    )
    return Evidence(
        kind=EvidenceKind.rain,
        summary=summary,
        happened_at=e.happened_at,
        member_id=None,
        is_estimate=False,
        record_ref=f"environment:{e.id}",
    )


def estimate_evidence(
    est: EstimatorOutput,
    lang: Language = Language.en,
    *,
    medium: GrowingMedium | None = None,
    today: date | None = None,
) -> Evidence | None:
    if est.ready_on is None:
        return None
    suffix = (
        ".refill" if medium is GrowingMedium.clay_pebbles_reservoir else ""
    )  # a refill, not a watering
    if today is not None and est.ready_on <= today:  # a past day is not "will be ready"
        text = COPY.t(lang, f"estimate.now{suffix}")
    else:
        text = COPY.t(lang, f"estimate.ready{suffix}", day=fmt_date(lang, est.ready_on))
    return Evidence(
        kind=EvidenceKind.estimate,
        summary=labelled_estimate(lang, text),
        happened_at=None,
        member_id=None,
        is_estimate=True,
        record_ref=None,
    )
