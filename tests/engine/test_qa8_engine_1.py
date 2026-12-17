"""QA round 8, engine batch 1: one regression test per finding."""

from __future__ import annotations

from typing import Any

import pytest

from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.enums import CareKind, DecisionSource, EnvironmentKind
from plantnurse.domain.services import CareInput
from tests.engine.conftest import EngineWorld
from tests.engine.support import DAY, HOUR, past_calibration


@pytest.mark.parametrize("failing", ["_count_clamps", "complete_if_covered"])
async def test_error_after_the_store_keeps_the_decision(  # A75, A76
    bare_world: EngineWorld, failing: str
) -> None:
    w = bare_world
    pid = await past_calibration(w)
    engine: Any = w.engine
    original = getattr(engine, failing)

    async def boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("database is locked")

    setattr(engine, failing, boom)
    result = await engine.evaluate_plant(pid)
    setattr(engine, failing, original)
    assert result.source is not DecisionSource.failure_default
    assert result.failure_kind is None
    current = await w.store.current(pid, result.local_date)
    assert current is not None and current.id == result.id


async def test_recent_waterings_survive_thirty_later_entries(bare_world: EngineWorld) -> None:
    w = bare_world  # A77
    pid = await w.new_plant()
    now = w.clock.now()
    await w.care.log_care(w.admin, pid, CareInput(kind=CareKind.water, happened_at=now - 2 * DAY))
    for i in range(30):
        await w.care.log_care(
            w.admin, pid, CareInput(kind=CareKind.rotate, happened_at=now - (i + 1) * HOUR)
        )
    state = await w.engine.evaluation_state(pid)
    assert [x.kind for x in state.recent_waterings] == [CareKind.water]


async def test_rain_hold_cites_the_latest_rain(bare_world: EngineWorld) -> None:
    w = bare_world  # B34
    pid = await past_calibration(w, outdoor=True, rain_exposed=True)
    now = w.clock.now()
    for n, ago in enumerate((20 * HOUR, 2 * HOUR)):
        await w.care.record_environment_event(
            SYSTEM,
            pid,
            EnvironmentKind.rain,
            amount_mm=3.0 + n,
            period_start=now - ago - HOUR,
            period_end=now - ago,
            dedupe_key=f"rain-{n}",
        )
    hold = next(h for h in (await w.engine.guarded_advice(pid)).holds if h.kind == "water")
    assert "4 mm" in hold.evidence[0].summary, hold.evidence[0].summary
