"""QA round 7 (2026-12-16), engine guards: one regression test per finding."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    EnvironmentKind,
    FeedAdvice,
    GrowingMedium,
    Language,
    PlantStatus,
)
from plantnurse.domain.ids import PlantId
from plantnurse.engine.guards import wording
from plantnurse.engine.guards.facts import Facts
from plantnurse.engine.guards.rules import feed_verdict
from tests.engine.conftest import EngineWorld
from tests.engine.support import HOUR, diagnosis, past_calibration

EN, UK = Language.en, Language.uk
FACTS = cast(
    Facts, SimpleNamespace(zone=ZoneInfo("Europe/Kyiv"), today=date(2026, 12, 16), names={})
)


def _est(ready_on: date) -> Any:
    return SimpleNamespace(ready_on=ready_on)


def test_uk_rain_amount_has_no_nested_parentheses() -> None:  # lang_engine_uk_inputs-2
    at = datetime(2026, 12, 16, 7, 5, tzinfo=UTC)
    ev = wording.rain_evidence(
        cast(Any, SimpleNamespace(id=1, happened_at=at, amount_mm=3.0)), FACTS, UK
    )
    line = f"Причина ({ev.summary})"
    assert line.count("(") == 1


async def _rained_on(w: EngineWorld, pid: PlantId) -> None:
    now = w.clock.now()
    await w.care.record_environment_event(
        SYSTEM,
        pid,
        EnvironmentKind.rain,
        amount_mm=4.0,
        period_start=now - 3 * HOUR,
        period_end=now - 2 * HOUR,
        dedupe_key=f"rain-{pid}",
    )


async def test_rain_evidence_only_on_a_rain_hold(bare_world: EngineWorld) -> None:
    w = bare_world  # lang_engine_uk_contract-2: a missing check is not explained by rain
    trouble = await w.new_plant(outdoor=True, rain_exposed=True, status=PlantStatus.critical)
    await _rained_on(w, trouble)
    hold = next(h for h in (await w.engine.guarded_advice(trouble)).holds if h.kind == "water")
    assert "rained" not in hold.reason and hold.evidence == ()
    healthy = await past_calibration(w, outdoor=True, rain_exposed=True)
    await _rained_on(w, healthy)
    hold = next(h for h in (await w.engine.guarded_advice(healthy)).holds if h.kind == "water")
    assert "rained" in hold.reason and hold.evidence[0].summary in hold.reason


@pytest.mark.parametrize("lang", [EN, UK])
def test_reservoir_estimate_names_a_refill_and_a_past_day_is_now(lang: Language) -> None:
    # lang_engine_uk_contract-1, lang_engine_uk_inputs-1, estimator_ukrainian-1
    soil = GrowingMedium.soil
    res = GrowingMedium.clay_pebbles_reservoir
    future, past = _est(date(2026, 12, 20)), _est(date(2026, 11, 11))
    today = FACTS.today
    f_soil = wording.estimate_evidence(future, lang, medium=soil, today=today)
    f_res = wording.estimate_evidence(future, lang, medium=res, today=today)
    p_soil = wording.estimate_evidence(past, lang, medium=soil, today=today)
    p_res = wording.estimate_evidence(past, lang, medium=res, today=today)
    assert f_soil and f_res and p_soil and p_res
    assert "2026" not in p_soil.summary and "11" not in p_soil.summary  # no stale date
    if lang is UK:
        assert "полив" in f_soil.summary and "полив" not in f_res.summary
        assert "доливати" in f_res.summary and "доливати" in p_res.summary
        assert "буде" not in p_soil.summary and "вже" in p_soil.summary
        assert "полив" in p_soil.summary and "полив" not in p_res.summary
    else:
        assert p_soil.summary == "probably ready now (estimate)"


@pytest.mark.parametrize(
    ("status", "dormant"),
    [(PlantStatus.critical, False), (PlantStatus.stressed, False), (PlantStatus.healthy, True)],
)
def test_restricted_reservoir_plant_gets_no_standalone_feed(
    status: PlantStatus, dormant: bool
) -> None:  # guards_contract-1
    v = feed_verdict(
        medium=GrowingMedium.clay_pebbles_reservoir, status=status, dormant=dormant, diagnosis=None
    )
    assert v.advice is FeedAdvice.held and v.key == "feed.reservoir"
    deficient = feed_verdict(  # rule 8 (a) still wins for a reservoir plant
        medium=GrowingMedium.clay_pebbles_reservoir,
        status=status,
        dormant=dormant,
        diagnosis=cast(Any, SimpleNamespace(content=diagnosis(nutrient=True))),
    )
    assert deficient.advice is FeedAdvice.half
    rotten = feed_verdict(
        medium=GrowingMedium.clay_pebbles_reservoir,
        status=status,
        dormant=dormant,
        diagnosis=cast(Any, SimpleNamespace(content=diagnosis(nutrient=True, rot=True))),
    )
    assert rotten.advice is FeedAdvice.held and rotten.key == "feed.reservoir"
    ok = feed_verdict(
        medium=GrowingMedium.clay_pebbles_reservoir,
        status=PlantStatus.healthy,
        dormant=False,
        diagnosis=None,
    )
    assert ok.advice is FeedAdvice.full
