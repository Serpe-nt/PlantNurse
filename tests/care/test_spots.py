"""Light advice: best spot in words, stepped moves, dark months, the seasonal look-ahead (section 5)."""

from __future__ import annotations

from datetime import date

from plantnurse.care.handlers import Handlers
from plantnurse.care.spots import spot_words
from plantnurse.domain.enums import (
    BestSpotOutcome,
    HeatmapSpotKind,
    IssueKey,
    LightBand,
    PlantStatus,
    RoomKind,
    TaskKind,
    Wall,
)
from plantnurse.domain.services import Room, RoomGeometry, WindowInput
from tests.care.conftest import DAY, CareWorld
from tests.care.stubs import LightScript, rated

JUNE = date(2027, 6, 15)
JANUARY = date(2027, 1, 15)
SOUTH_SILL = "Room: on the sill of the south window"


async def home(w: CareWorld) -> tuple[int, int]:
    """The quick room (a south window) and its window id."""
    room = await w.inventory.room(await w.room())
    return room.id, room.windows[0].id


async def test_a_home_where_exactly_one_area_suits_the_species_returns_it_in_words(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(JUNE)
    room_id, window_id = await home(w)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(
        dli=0.8,
        candidates=[
            rated(room_id, 2.0, 2.0, 4.0, window_id=window_id),
            rated(room_id, 0.5, 0.5, 0.6, kind=HeatmapSpotKind.plant),
        ],
    )
    advice = await w.advisor.best_spot(pid)
    assert advice.outcome is BestSpotOutcome.move and advice.key == "spot.move"
    assert advice.current_band is LightBand.too_dark and advice.current_dli == 0.8
    assert [s.place.words for s in advice.spots] == [SOUTH_SILL]
    assert advice.spots[0].place.band is LightBand.good and advice.is_estimate
    assert advice.spots[0].step is None  # nothing lies between 0.8 and 4.0


async def test_nothing_reaching_survival_is_its_own_result(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    room_id, window_id = await home(w)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(
        dli=0.3, candidates=[rated(room_id, 2, 2, 0.5, window_id=window_id)]
    )
    advice = await w.advisor.best_spot(pid)
    assert advice.outcome is BestSpotOutcome.no_adequate_spot and advice.spots == ()
    assert advice.text == "No spot in your home is bright enough for this plant."


async def test_a_spot_more_than_twice_as_bright_comes_as_a_stepped_move(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    room_id, window_id = await home(w)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(
        dli=1.2,
        candidates=[
            rated(room_id, 2.0, 2.0, 4.0, window_id=window_id),
            rated(room_id, 1.0, 1.0, 2.6, kind=HeatmapSpotKind.wall_band),  # about halfway
            rated(room_id, 3.0, 1.0, 1.5, kind=HeatmapSpotKind.wall_band),
        ],
    )
    advice = await w.advisor.best_spot(pid)
    top = advice.spots[0]
    assert top.place.growing_season_dli == 4.0 and top.step is not None
    assert (top.step.first.growing_season_dli, top.step.days) == (2.6, 7)
    assert top.step.text == "First 7 days here, then the final spot."
    # a spot less than twice as bright needs no step
    w.light.scripts[pid] = LightScript(
        dli=2.0, candidates=[rated(room_id, 2, 2, 3.5, window_id=window_id)]
    )
    again = await w.advisor.best_spot(pid)
    assert again.spots[0].step is None


async def test_in_a_dark_month_spots_are_only_compared(world: CareWorld) -> None:
    w = world
    w.set_today(JANUARY)
    room_id, window_id = await home(w)
    best, other = await w.plant(), await w.plant()
    w.light.scripts[best] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 0.7, window_id=window_id)]
    )
    advice = await w.advisor.best_spot(best)
    assert advice.outcome is BestSpotOutcome.brightest_already
    assert advice.text == "This is the brightest spot you have." and advice.spots == ()
    w.light.scripts[other] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 0.9, window_id=window_id)]
    )
    compare = await w.advisor.best_spot(other)
    assert compare.outcome is BestSpotOutcome.compare_only and compare.spots[0].place.band is None
    assert "enough" not in compare.text and "inadequate" not in compare.text


async def test_scorch_drops_scorching_candidates_and_fine_needs_no_move(world: CareWorld) -> None:
    w = world
    w.set_today(JUNE)
    room_id, window_id = await home(w)
    pid, fine = await w.plant(), await w.plant()
    w.light.scripts[pid] = LightScript(
        dli=9.0,
        scorch=True,
        candidates=[
            rated(room_id, 2, 2, 5.0, window_id=window_id, scorch=True),
            rated(room_id, 1, 1, 4.0, kind=HeatmapSpotKind.wall_band),
        ],
    )
    advice = await w.advisor.best_spot(pid)
    assert advice.outcome is BestSpotOutcome.move
    assert [s.place.scorch for s in advice.spots] == [False]
    w.light.scripts[fine] = LightScript(dli=4.0)
    assert (await w.advisor.best_spot(fine)).outcome is BestSpotOutcome.fine


async def test_spring_scorch_warning_and_hold_in_place(world: CareWorld) -> None:
    w = world
    w.set_today(date(2027, 2, 10))
    room_id, window_id = await home(w)
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(
        dli=4.0,
        spring_scorch=frozenset({4}),
        candidates=[rated(room_id, 2, 2, 5, window_id=window_id)],
    )
    advice = await w.advisor.best_spot(pid)
    assert advice.outcome is BestSpotOutcome.fine
    assert advice.scorch_warning == (
        "From April this spot gets strong direct sun; move it back from the window before then."
    )
    # the first two weeks of an episode: no move advice unless the diagnosis names light
    w.set_today(JUNE)
    dim = await w.plant()
    w.light.scripts[dim] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 4.0, window_id=window_id)]
    )
    await w.set_status(dim, PlantStatus.stressed)
    await w.drain()
    assert (await w.advisor.best_spot(dim)).outcome is BestSpotOutcome.hold_in_place
    await w.diagnose(dim, issue_key=IssueKey.low_light)
    assert (await w.advisor.best_spot(dim)).outcome is BestSpotOutcome.move
    w.advance(days=15)
    other = await w.plant()
    w.light.scripts[other] = LightScript(
        dli=0.8, candidates=[rated(room_id, 2, 2, 4.0, window_id=window_id)]
    )
    assert (await w.advisor.best_spot(other)).outcome is BestSpotOutcome.move


# -- words ------------------------------------------------------------------------------------------


async def make_room(w: CareWorld, *windows: WindowInput) -> Room:
    return await w.inventory.create_room(
        w.admin,
        RoomGeometry(
            name="Hall", kind=RoomKind.indoor, width_m=4.0, depth_m=4.0, height_m=2.5, rotation_deg=0.0,
            windows=windows,
        ),
    )  # fmt: skip


def window(offset: float = 1.0, wall: Wall = Wall.A) -> WindowInput:
    return WindowInput(wall=wall, offset_m=offset, width_m=1.5, height_m=1.4, sill_m=0.8)


async def test_words_are_relative_to_the_nearest_window(world: CareWorld) -> None:
    w = world
    room = await make_room(w, window())  # wall A faces north at rotation 0; centre at x = 1.75
    win = room.windows[0].id

    def words(
        x: float, y: float, h: float = 0.8, kind: HeatmapSpotKind = HeatmapSpotKind.wall_band
    ) -> str:
        return spot_words(room, rated(room.id, x, y, 3.0, kind=kind, height=h, window_id=win))

    assert words(1.75, 3.9, kind=HeatmapSpotKind.sill) == "Hall: on the sill of the north window"
    assert words(1.75, 3.5) == "Hall: right by the north window at table height"
    assert words(1.75, 2.9) == "Hall: about a metre back from the north window at table height"
    assert (
        words(1.75, 1.5, 1.2) == "Hall: about 2.5 metres back from the north window at shelf height"
    )
    assert words(3.8, 3.5, 0.3) == "Hall: right by the north window, to its right at floor level"
    assert words(0.1, 3.5) == "Hall: right by the north window, to its left at table height"


async def test_windows_of_one_direction_are_numbered_and_a_windowless_room_uses_walls(
    world: CareWorld,
) -> None:
    w = world
    two = await make_room(w, window(0.2), window(2.3))
    second = two.windows[1].id
    spot = rated(two.id, 3.0, 3.8, 3.0, kind=HeatmapSpotKind.sill, window_id=second)
    assert spot_words(two, spot) == "Hall: on the sill of the north window 2"
    bare = await make_room(w)
    assert (
        spot_words(bare, rated(bare.id, 1.0, 2.0, 3.0, height=0.8))
        == "Hall: about 1 metres from wall D"
    )


# -- the seasonal look-ahead ------------------------------------------------------------------------


async def test_look_ahead_makes_one_advisory_per_season_and_never_duplicates(
    world: CareWorld,
) -> None:
    w = world
    w.set_today(date(2026, 12, 1))
    changing, flat = await w.plant(), await w.plant()
    brighter = {m: 4.0 for m in range(3, 10)}
    w.light.scripts[changing] = LightScript(
        dli=2.0, month_dli=brighter, spring_scorch=frozenset({4})
    )
    w.light.scripts[flat] = LightScript(dli=2.0)
    handlers = Handlers(w.advisor)
    seen: dict[int, date] = {}
    for offset in range(365):
        w.set_today(date(2026, 12, 1) + DAY * offset)
        await handlers.job_daily(w.clock.now())
        for occ in await w.tasks.open_for_plant(changing):
            if occ.kind is TaskKind.seasonal_advice:
                seen.setdefault(occ.id, w.today)
    advisories = [
        o for o in await w.tasks.open_for_plant(changing) if o.kind is TaskKind.seasonal_advice
    ]
    assert [(o.payload or {})["month"] for o in advisories] == ["2027-03", "2027-10"]
    assert [(o.payload or {})["band"] for o in advisories] == ["good", "low"]
    assert [d.isoformat() for d in sorted(seen.values())] == ["2027-02-08", "2027-09-10"]
    assert all(o.origin.value == "seasonal_advice" for o in advisories)
    assert [
        o for o in await w.tasks.open_for_plant(flat) if o.kind is TaskKind.seasonal_advice
    ] == []
