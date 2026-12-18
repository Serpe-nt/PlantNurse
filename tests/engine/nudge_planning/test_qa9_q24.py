"""QA round 9, batch Q24: legacy multi-plant urgent alerts survive a purge; alerts for archived plants
are not sent."""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import update

from plantnurse.db.models.engine import NudgeRow
from plantnurse.domain.enums import NudgeKind, PestType, UrgentAlertKind
from plantnurse.domain.nudges import (
    FrostPayload,
    PestsNearbyPayload,
    UrgentAlertContent,
    UrgentAlerts,
)
from plantnurse.domain.services import Inventory
from tests.engine.nudge_planning.conftest import NudgeWorld
from tests.engine.support import past_calibration

MONDAY = date(2026, 11, 30)
TUESDAY = date(2026, 12, 1)


async def test_v100_multi_plant_alert_survives_purge_of_its_first_plant_after_restart(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    basil = await past_calibration(nw.w)
    rosemary = await past_calibration(nw.w)
    now = nw.clock.now()
    alert = await nw.w.container.get(UrgentAlerts).raise_alert(
        "frost:v100-upgrade:2026-12-01",
        UrgentAlertKind.frost,
        (basil, rosemary),
        FrostPayload(
            forecast_min_c=-2.0, species_min_c=None, first_cold_hour=now + timedelta(hours=4)
        ),
    )
    # The row as v1.0.0 stored it (plant_id = the first plant); 1.1.0 shipped no migration for it.
    async with nw.w.db.transaction() as session:
        await session.execute(
            update(NudgeRow).where(NudgeRow.id == alert.id).values(plant_id=int(basil))
        )
    for hook in nw.w.container.startup_hooks:  # the process restarts after the upgrade
        await hook()
        await hook()  # and a repeat changes nothing more

    await nw.w.container.get(Inventory).purge(nw.w.admin, basil)

    still_open = await nw.store.open_alerts(alert.local_date, rosemary)
    assert alert.id in [n.id for n in still_open]


async def test_urgent_alert_for_a_plant_archived_before_release_is_cancelled(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    other = await past_calibration(nw.w)
    nw.at(23, 0, day=MONDAY)
    await nw.w.container.get(UrgentAlerts).raise_alert(
        f"pests_nearby:{plant}:{other}",
        UrgentAlertKind.pests_nearby,
        (plant,),
        PestsNearbyPayload(pest_type=PestType.aphids, source_plant_id=other, occurrence_id=None),
    )
    await nw.settle()
    nw.at(23, 30, day=MONDAY)
    await nw.w.container.get(Inventory).archive(nw.w.admin, plant)
    await nw.settle()
    await nw.set_clock_time(7, 0, day=TUESDAY)
    assert [
        n
        for n in await nw.delivered(NudgeKind.urgent_alert)
        if isinstance(n.content, UrgentAlertContent) and plant in n.content.plant_ids
    ] == []


async def test_multi_plant_alert_is_still_sent_while_one_plant_is_kept(
    nudge_world: NudgeWorld,
) -> None:
    nw = nudge_world
    plant = await past_calibration(nw.w)
    other = await past_calibration(nw.w)
    nw.at(23, 0, day=MONDAY)
    await nw.w.container.get(UrgentAlerts).raise_alert(
        "pests_nearby:both",
        UrgentAlertKind.pests_nearby,
        (plant, other),
        PestsNearbyPayload(pest_type=PestType.aphids, source_plant_id=other, occurrence_id=None),
    )
    await nw.settle()
    nw.at(23, 30, day=MONDAY)
    await nw.w.container.get(Inventory).archive(nw.w.admin, plant)
    await nw.settle()
    await nw.set_clock_time(7, 0, day=TUESDAY)
    assert await nw.delivered(NudgeKind.urgent_alert)
