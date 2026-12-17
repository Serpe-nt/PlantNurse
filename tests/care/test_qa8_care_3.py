"""QA round 8, care batch 3: report membership by archive date, half-metre rounding, scorch with no shade."""

from __future__ import annotations

from datetime import date

from plantnurse.care.spots import spot_words
from plantnurse.domain.enums import BestSpotOutcome, HeatmapSpotKind, Language
from tests.care.conftest import CareWorld
from tests.care.stubs import LightScript, rated
from tests.care.test_spots import home, make_room, window


async def test_a_plant_archived_after_the_month_ended_stays_in_that_month_report(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(date(2026, 10, 20))
    kept, gone_early = await w.plant(), await w.plant()
    await w.drain()
    w.set_today(date(2026, 11, 10))
    await w.inventory.archive(w.admin, gone_early)  # archived inside November: not in its report
    w.set_today(date(2026, 12, 2))
    await w.inventory.archive(w.admin, kept)  # archived after November: the late build keeps it
    report = await w.advisor.build_report("2026-11")
    assert {p.plant_id for p in report.plants} == {kept}


async def test_half_metre_ties_round_up_and_one_metre_is_singular(world: CareWorld) -> None:
    w = world
    bare = await make_room(w)
    for x, text in [
        (0.25, "Hall: about 0.5 metres from wall D"),
        (1.0, "Hall: about 1 metre from wall D"),
        (1.25, "Hall: about 1.5 metres from wall D"),
    ]:
        assert spot_words(bare, rated(bare.id, x, 2.0, 3.0, height=0.8)) == text
    assert (
        spot_words(bare, rated(bare.id, 1.0, 2.0, 3.0, height=0.8), Language.uk)
        == "Hall: приблизно 1 м від стіни D"
    )
    room = await make_room(w, window())
    win = room.windows[0].id
    # wall A is at y = 4.0: 1.25 m back and 2.25 m back
    back = rated(room.id, 1.75, 2.75, 3.0, kind=HeatmapSpotKind.wall_band, window_id=win)
    assert "about 1.5 metres back" in spot_words(room, back)
    back = rated(room.id, 1.75, 1.75, 3.0, kind=HeatmapSpotKind.wall_band, window_id=win)
    assert "about 2.5 metres back" in spot_words(room, back)


async def test_a_scorch_plant_with_no_shadier_spot_is_not_told_to_find_more_light(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(date(2027, 6, 15))
    room_id, window_id = await home(w)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(
        dli=9.0,
        scorch=True,
        candidates=[
            rated(room_id, 2, 2, 5.0, window_id=window_id, scorch=True),
            rated(room_id, 1, 1, 0.4, kind=HeatmapSpotKind.wall_band),
        ],
    )
    advice = await w.advisor.best_spot(pid)
    assert advice.outcome is not BestSpotOutcome.no_adequate_spot and advice.spots == ()
    assert "bright enough" not in advice.text and "window" in advice.text
    uk = await w.advisor.best_spot(pid, lang=Language.uk)
    assert uk.text != advice.text and "достатньо світлого" not in uk.text
