"""N2 (QA round 3): the pest watch ends with the new_to_home risk (care-advisor.md 2.2 rule 3)."""

from __future__ import annotations

from plantnurse.domain.enums import ProtocolKind, ProtocolState, StandingRiskKind
from tests.care.conftest import CareWorld
from tests.care.test_pests import watch_checks


async def test_an_ignored_pest_watch_ends_cancelled_when_the_new_to_home_risk_closes(
    world: CareWorld,
) -> None:
    w = world
    pid = await w.plant(new_to_home_on=w.today)
    (first,) = await watch_checks(w, pid)
    assert {r.kind for r in await w.advisor.evaluate_risks(pid)} == {StandingRiskKind.new_to_home}
    w.advance(days=13)
    assert {r.kind for r in await w.advisor.evaluate_risks(pid)} == {StandingRiskKind.new_to_home}
    assert [o.id for o in await watch_checks(w, pid)] == [first.id]  # still inside the 14 days
    w.advance(days=1 + 60)  # the risk closes; the watch must not linger for months
    assert await w.advisor.evaluate_risks(pid) == ()
    await w.drain()
    assert await watch_checks(w, pid) == []
    (watch,) = await w.advisor.store.protocols(plant_id=pid, kind=ProtocolKind.pest_watch)
    assert watch.state is ProtocolState.cancelled
    assert (await w.tasks.get(first.id)).state.value == "cancelled"
    again = await w.advisor.evaluate_risks(pid)  # a second run changes nothing
    assert again == () and await watch_checks(w, pid) == []
