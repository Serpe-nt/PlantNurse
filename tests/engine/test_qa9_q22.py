"""QA round 9, batch Q22 (engine): no feeding in the dark months (care-rules.md section 7 rule 7)."""

from __future__ import annotations

from datetime import UTC, datetime

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import (
    FeedAdvice,
    GrowingMedium,
    Language,
    PlantStatus,
    WateringSensitivity,
)
from plantnurse.engine.guards.copy import COPY
from tests.engine.conftest import EngineWorld
from tests.engine.support import diagnosis

JUNE = datetime(2027, 6, 10, 5, 0, tzinfo=UTC)


async def test_b046_healthy_plant_is_not_advised_to_feed_in_a_dark_month(
    bare_world: EngineWorld,
) -> None:
    w = bare_world  # the clock starts on 2026-12-01: a dark month under the latitude fallback
    pid = await w.new_plant(sensitivity=WateringSensitivity.average, status=PlantStatus.healthy)
    advice = await w.engine.guarded_advice(pid)
    assert advice.feed is FeedAdvice.held
    hold = next(h for h in advice.holds if h.kind == "feed")
    assert hold.reason == COPY.t(Language.en, "feed.dark")
    uk = await w.engine.guarded_advice(pid, lang=Language.uk)
    assert next(h for h in uk.holds if h.kind == "feed").reason == COPY.t(Language.uk, "feed.dark")


async def test_b046_feeding_resumes_in_a_growing_month(bare_world: EngineWorld) -> None:
    w = bare_world
    w.clock.set(JUNE)
    pid = await w.new_plant(sensitivity=WateringSensitivity.average, status=PlantStatus.healthy)
    advice = await w.engine.guarded_advice(pid)
    assert advice.feed is FeedAdvice.full
    assert not [h for h in advice.holds if h.kind == "feed"]


async def test_b046_dark_month_keeps_the_settled_feeding_rules_otherwise(
    bare_world: EngineWorld,
) -> None:
    w = bare_world  # December
    crit = await w.new_plant(status=PlantStatus.critical)
    await w.health.record_diagnosis(SYSTEM, crit, diagnosis(nutrient=True), analysis_id=None)
    assert (await w.engine.guarded_advice(crit)).feed is FeedAdvice.half  # rule 8 (a) still wins
    reservoir = await w.new_plant(medium=GrowingMedium.clay_pebbles_reservoir)
    assert (await w.engine.guarded_advice(reservoir)).feed is FeedAdvice.full  # rule 8 (b)
