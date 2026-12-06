"""Criteria 19, 19a and 20: keys, byte-identical tables, canopy samples, timings."""

from __future__ import annotations

import time
from dataclasses import replace

import numpy as np
import pytest

from plantnurse.domain.enums import GlazingPreset, Wall, WallReflectance
from plantnurse.light import (
    Overhang,
    PlantPosition,
    PlantTable,
    Room,
    RoomTable,
    build_plant_table,
    build_room_table,
    canopy_samples,
    constants_fingerprint,
    make_room,
    plant_hash,
    room_hash,
    table_key,
)
from plantnurse.light import constants as C

from ._helpers import room, win

POS = PlantPosition(2.0, 2.5, 0.9, 0.5)


def two_windows(walls: WallReflectance = WallReflectance.medium) -> Room:
    return room(
        [
            win(Wall.B, offset=1.0, width=1.2, height=1.4, sill=0.85),
            win(Wall.D, offset=2.0, width=1.0, height=1.2, sill=0.9, overhang=Overhang(0.5, 2.3)),
        ],
        walls=walls,
    )


def test_identical_geometry_is_byte_identical() -> None:
    a, b = two_windows(), two_windows()
    assert build_plant_table(a, POS).to_bytes() == build_plant_table(b, POS).to_bytes()
    assert build_room_table(a).to_bytes() == build_room_table(b).to_bytes()
    assert room_hash(a) == room_hash(b) and plant_hash(a, POS) == plant_hash(b, POS)


def test_window_order_does_not_matter() -> None:
    w1, w2 = two_windows().windows
    assert room_hash(room([w1, w2])) == room_hash(room([w2, w1]))
    assert (
        build_room_table(room([w1, w2])).to_bytes() == build_room_table(room([w2, w1])).to_bytes()
    )


def test_tables_round_trip_through_bytes() -> None:
    rm = two_windows()
    plant, rt = build_plant_table(rm, POS), build_room_table(rm)
    p2, r2 = PlantTable.from_bytes(plant.to_bytes()), RoomTable.from_bytes(rt.to_bytes())
    assert p2.to_bytes() == plant.to_bytes() and r2.to_bytes() == rt.to_bytes()
    assert np.array_equal(p2.direct, plant.direct) and p2.key == plant.key
    assert r2.flux == rt.flux and np.array_equal(r2.beam_area, rt.beam_area)


def test_every_geometry_field_changes_the_hash() -> None:
    base = two_windows()
    w1, w2 = base.windows
    variants = {
        "width": replace(base, width_m=4.5),
        "depth": replace(base, depth_m=5.5),
        "height": replace(base, height_m=2.8),
        "rotation": replace(base, rotation_deg=10.0),
        "walls": replace(base, wall_reflectance=0.6),
        "offset": replace(base, windows=(replace(w1, offset_m=1.1), w2)),
        "wwidth": replace(base, windows=(replace(w1, width_m=1.3), w2)),
        "wheight": replace(base, windows=(replace(w1, height_m=1.5), w2)),
        "sill": replace(base, windows=(replace(w1, sill_m=0.9), w2)),
        "reveal": replace(base, windows=(replace(w1, reveal_m=0.3), w2)),
        "wall": replace(base, windows=(replace(w1, wall=Wall.C), w2)),
        "glazed": replace(base, windows=(replace(w1, glazed_fraction=0.7), w2)),
        "obstruction": replace(base, windows=(replace(w1, obstruction_deg=(5.0,) * 24), w2)),
        "overhang": replace(base, windows=(w1, replace(w2, overhang=Overhang(0.5, 2.4)))),
        "no overhang": replace(base, windows=(w1, replace(w2, overhang=None))),
    }
    seen = {room_hash(base)}
    for name, r in variants.items():
        h = room_hash(r)
        assert h not in seen, name
        seen.add(h)
    # sub-millimetre and sub-0.01 degree changes do not
    assert room_hash(replace(base, width_m=4.0004)) == room_hash(base)
    assert room_hash(replace(base, rotation_deg=0.004)) == room_hash(base)
    # plant fields
    ph = {
        plant_hash(base, p)
        for p in (
            POS,
            replace(POS, x_m=2.1),
            replace(POS, y_m=2.6),
            replace(POS, canopy_height_m=1.0),
            replace(POS, canopy_width_m=0.7),
        )
    }
    assert len(ph) == 5
    assert plant_hash(base, POS) != plant_hash(variants["rotation"], POS)


def test_version_change_changes_key_not_geometry_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    rm = two_windows()
    geo, key = room_hash(rm), table_key(room_hash(rm))
    monkeypatch.setattr(C, "MODEL_VERSION", "99")
    assert room_hash(rm) == geo and table_key(geo) != key
    monkeypatch.undo()
    monkeypatch.setattr(C, "CONSTANTS_VERSION", "99")
    assert room_hash(rm) == geo and table_key(geo) != key
    assert build_room_table(rm).key == (geo, C.model_key())


# Fingerprint of light/constants.py for each CONSTANTS_VERSION. Change a value without bumping the
# version and this fails; bump the version and add the new fingerprint here.
PINNED = {"1": "3f0fc46762ba891a5d9ecabbc058d8f1cb342fdb748bce7e02a8dbb7423ff28f"}


def test_constants_are_pinned_to_their_version() -> None:
    assert C.CONSTANTS_VERSION in PINNED, "CONSTANTS_VERSION was bumped: pin its fingerprint"
    assert constants_fingerprint() == PINNED[C.CONSTANTS_VERSION], (
        "a value in light/constants.py changed: bump CONSTANTS_VERSION and pin the new fingerprint"
    )


def test_changing_a_constant_changes_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    before = constants_fingerprint()
    monkeypatch.setattr(C, "FLOOR_REFLECTANCE", 0.31)
    assert constants_fingerprint() != before


@pytest.mark.parametrize(("width", "count"), [(0.29, 1), (0.30, 3), (0.59, 3), (0.60, 5)])
def test_canopy_sample_counts(width: float, count: int) -> None:
    rm = two_windows()
    pts = canopy_samples(rm, replace(POS, canopy_width_m=width), 0)
    assert len(pts) == count and (pts[:, 2] == POS.canopy_height_m).all()
    if count == 3:  # along the dominant window's wall (B: along y)
        assert pts[1, 0] == pts[0, 0] and pts[1, 1] == pytest.approx(pts[0, 1] + width / 3)
    if count == 5:
        assert pts[1, 1] == pts[0, 1] and pts[3, 0] == pts[0, 0]
    assert len(build_plant_table(rm, replace(POS, canopy_width_m=width)).samples) == count


def test_tilted_plane_faces_the_dominant_window_and_never_down() -> None:
    rm = room([win(Wall.A, offset=1.0, width=2.0, height=1.2, sill=0.9)])
    t = build_plant_table(rm, PlantPosition(2.0, 2.0, 1.5, 0.2))
    nx, ny, nz = t.tilt_normal
    assert nz == 0.0  # the window's centroid (1.5 m) is below the canopy: clamped to horizontal
    assert ny == pytest.approx(1.0) and nx == pytest.approx(0.0, abs=1e-9)
    low = build_plant_table(rm, PlantPosition(2.0, 2.0, 0.4, 0.2))
    assert low.tilt_normal[2] > 0 and low.dominant_window == 0
    assert np.linalg.norm(low.tilt_normal) == pytest.approx(1.0)


def test_polar_night_gives_no_direct_light() -> None:
    from plantnurse.light import Plane, point_irradiance

    rm = two_windows()
    got = point_irradiance(
        build_plant_table(rm, POS), build_room_table(rm), 0, Plane.LEVEL, (180.0, -5.0), 500, 0, 0
    )
    assert got.total == 0.0


@pytest.mark.timing
def test_building_times_are_under_a_second() -> None:
    rm = two_windows()
    pos = PlantPosition(2.0, 2.5, 0.9, 0.7)  # five canopy samples, two windows
    t0 = time.perf_counter()
    plant = build_plant_table(rm, pos)
    t1 = time.perf_counter()
    build_room_table(rm)
    t2 = time.perf_counter()
    print(f"plant table {t1 - t0:.3f} s, room table {t2 - t1:.3f} s")
    assert len(plant.samples) == 5
    assert t1 - t0 < 1.0 and t2 - t1 < 1.0
    assert len(plant.to_bytes()) < 1_000_000
    assert make_room(4, 5, 2.6, 0, [], WallReflectance.dark).windows == ()


@pytest.mark.parametrize("field", ["glazing", "obstruction", "glazed"])
def test_windows_differing_only_in_non_geometry_fields_order_independently(
    field: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # identical geometry would overlap and fail validation: skip it, the ordering is under test
    monkeypatch.setattr("plantnurse.light.frame.validate_room_geometry", lambda *a, **k: None)
    base = win(Wall.B, offset=1.0, width=1.2, height=1.4, sill=0.85)
    other = {
        "glazing": replace(base, glazing=GlazingPreset.single),
        "obstruction": replace(base, obstruction_deg=(25.0,) * 24),
        "glazed": replace(base, glazed_fraction=0.6),
    }[field]
    a, b = room([base, other]), room([other, base])
    assert a.windows == b.windows
    assert room_hash(a) == room_hash(b)
    pa, pb = build_plant_table(a, POS), build_plant_table(b, POS)
    assert pa.dominant_window == pb.dominant_window
    assert pa.to_bytes() == pb.to_bytes()
    assert build_room_table(a).to_bytes() == build_room_table(b).to_bytes()
