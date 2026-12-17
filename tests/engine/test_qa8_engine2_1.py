"""QA round 8: purging one plant of a multi-plant urgent alert keeps the alert for the others."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.domain.enums import NudgeKind, UrgentAlertKind
from plantnurse.domain.nudges import FrostPayload, UrgentAlerts
from tests.engine.nudge_planning import conftest as nudge_conftest
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.support import past_calibration

nudge_world = nudge_conftest.nudge_world  # the fixture of the nudge-planning world


async def test_purging_the_first_plant_of_a_two_plant_alert_keeps_the_alert(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    first, second = await past_calibration(nw.w), await past_calibration(nw.w)
    now = nw.clock.now()
    alert = await nw.w.container.get(UrgentAlerts).raise_alert(
        "frost:multi:2026-12-01",
        UrgentAlertKind.frost,
        (first, second),
        FrostPayload(
            forecast_min_c=-2.0, species_min_c=None, first_cold_hour=now + timedelta(hours=4)
        ),
    )
    assert alert.plant_id is None
    await nw.w.inventory.purge(nw.w.admin, first)
    kept = await nw.nudges(NudgeKind.urgent_alert)
    assert [n.id for n in kept] == [alert.id]
