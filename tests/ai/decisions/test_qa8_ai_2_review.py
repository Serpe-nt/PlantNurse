"""QA8 A14: a crash after record_review and before mark_applied must not record the review twice."""

from __future__ import annotations

import pytest

from plantnurse.ai.analyses import Analyses
from plantnurse.domain.enums import PlantStatus
from tests.ai.conftest import *  # noqa: F403
from tests.ai.decisions.conftest import *  # noqa: F403
from tests.ai.decisions.conftest import Rig, review_output
from tests.fakes.claude_client import ok


async def test_a14_repair_after_a_crash_before_mark_applied_records_once(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    plant = await rig.plant("Fern", status=PlantStatus.critical)
    rig.fake.script("weekly_review", ok(review_output(digest="Fern digest.")))
    original = Analyses.mark_applied
    crashes = {"n": 0}

    async def crash_once(self, key):  # type: ignore[no-untyped-def]
        crashes["n"] += 1
        if crashes["n"] == 1:
            raise RuntimeError("simulated crash")
        return await original(self, key)

    def recorded() -> int:
        return sum(
            1
            for h in rig.services.store.health_log
            if h.plant_id == plant and h.kind.value == "weekly_review"
        )

    monkeypatch.setattr(Analyses, "mark_applied", crash_once)
    await rig.reviewer.run(rig.clock.now())
    assert recorded() == 1
    await rig.reviewer.run(
        rig.clock.now()
    )  # repair: the review is there, only mark_applied is redone
    assert recorded() == 1 and crashes["n"] == 2 and rig.calls("weekly_review") == 1
    await rig.reviewer.run(rig.clock.now())  # applied now: nothing more happens
    assert crashes["n"] == 2 and recorded() == 1
