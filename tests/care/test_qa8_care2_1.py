"""QA round 8, care batch 2-1: the rescue plan's feed step follows the guard's half strength."""

from __future__ import annotations

import pytest

from plantnurse.care.copy import CARE
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import DiagnosisAction as A
from plantnurse.domain.enums import FeedAdvice, Language, PlantStatus
from plantnurse.domain.ids import PlantId
from tests.care.conftest import CareWorld
from tests.care.stubs import plan_of
from tests.care.test_recovery import jobs


async def _step(w: CareWorld, feed: FeedAdvice, lang: Language) -> tuple[bool, str]:
    w.ai.rescue_script = plan_of((0, A.feed, "Feed the plant."))
    pid = await w.plant(status=PlantStatus.critical)
    await jobs(w)
    engine = w.advisor.d.engine
    real = engine.guarded_advice

    async def advice(plant_id: PlantId, *, lang: Language = Language.en) -> GuardedAdvice:
        return (await real(plant_id, lang=lang)).model_copy(update={"feed": feed})

    engine.guarded_advice = advice  # type: ignore[method-assign]
    plan = await w.advisor.current_plan(pid, lang=lang)
    assert plan is not None
    step = next(s for s in plan.steps if s.action is A.feed)
    return step.held, step.wording


@pytest.mark.parametrize("lang", [Language.en, Language.uk])
async def test_a_half_strength_feed_step_says_so_and_is_not_held(
    world: CareWorld, lang: Language
) -> None:
    held, wording = await _step(world, FeedAdvice.half, lang)
    assert not held and wording == CARE.t(lang, "plan.feed_half")
    assert (
        wording
        == {Language.en: "Feed at half strength", Language.uk: "Підживіть у половинній дозі"}[lang]
    )


async def test_a_full_strength_feed_step_keeps_the_plan_wording(world: CareWorld) -> None:
    held, wording = await _step(world, FeedAdvice.full, Language.en)
    assert not held and wording == "Feed the plant."
