"""Table rows to DTOs for Inventory."""

from __future__ import annotations

from collections.abc import Sequence

from plantnurse.db.models.services import PlantPlacementRow, PlantRow, RoomRow, WindowRow
from plantnurse.domain.enums import RoomKind
from plantnurse.domain.ids import MemberId, PlacementId, PlantId, RoomId, SpeciesKey, WindowId
from plantnurse.domain.services import (
    ObstructionProfile,
    OutdoorSetup,
    Overhang,
    Placement,
    Plant,
    Room,
    Window,
)


def window_of(row: WindowRow) -> Window:
    overhang = None
    if row.overhang_depth_m is not None and row.overhang_height_m is not None:
        overhang = Overhang(depth_m=row.overhang_depth_m, height_m=row.overhang_height_m)
    return Window(
        id=WindowId(row.id),
        room_id=RoomId(row.room_id),
        wall=row.wall,
        offset_m=row.offset_m,
        width_m=row.width_m,
        height_m=row.height_m,
        sill_m=row.sill_m,
        reveal_depth_m=row.reveal_depth_m,
        glazing=row.glazing,
        glazed_fraction=row.glazed_fraction,
        opens_for_airing=row.opens_for_airing,
        obstruction=ObstructionProfile(elevations_deg=tuple(row.obstruction)),
        overhang=overhang,
    )


def room_of(row: RoomRow, windows: Sequence[WindowRow]) -> Room:
    outdoor = None
    if row.kind is RoomKind.outdoor and row.railing is not None:
        outdoor = OutdoorSetup(
            slab_above=bool(row.slab_above),
            slab_height_m=row.slab_height_m if row.slab_height_m is not None else 2.5,
            slab_depth_m=row.slab_depth_m if row.slab_depth_m is not None else 1.5,
            railing=row.railing,
            railing_height_m=row.railing_height_m if row.railing_height_m is not None else 1.0,
            railing_distance_m=row.railing_distance_m
            if row.railing_distance_m is not None
            else 1.5,
        )
    return Room(
        id=RoomId(row.id),
        name=row.name,
        kind=row.kind,
        width_m=row.width_m,
        depth_m=row.depth_m,
        height_m=row.height_m,
        rotation_deg=row.rotation_deg,
        wall_reflectance=row.wall_reflectance,
        outdoor=outdoor,
        windows=tuple(window_of(w) for w in sorted(windows, key=lambda w: w.id)),
        revision=row.revision,
    )


def placement_of(row: PlantPlacementRow) -> Placement:
    return Placement(
        id=PlacementId(row.id),
        plant_id=PlantId(row.plant_id),
        room_id=RoomId(row.room_id),
        x_m=row.x_m,
        y_m=row.y_m,
        canopy_height_m=row.canopy_height_m,
        height_preset=row.height_preset,
        height_source=row.height_source,
        canopy_width_m=row.canopy_width_m,
        window_id=None if row.window_id is None else WindowId(row.window_id),
        spot_distance=row.spot_distance,
        spot_side=row.spot_side,
        effective_from=row.effective_from,
        recorded_at=row.recorded_at,
    )


def plant_of(row: PlantRow, placement: PlantPlacementRow | None) -> Plant:
    return Plant(
        id=PlantId(row.id),
        nickname=row.nickname,
        species_key=None if row.species_key is None else SpeciesKey(row.species_key),
        species_name=row.species_name,
        species_confidence=row.species_confidence,
        species_confirmed=row.species_confirmed,
        medium=row.medium,
        pot_size=row.pot_size,
        pot_diameter_cm=row.pot_diameter_cm,
        pot_height_cm=row.pot_height_cm,
        pot_material=row.pot_material,
        drainage=row.drainage,
        saucer=row.saucer,
        plant_height_cm=row.plant_height_cm,
        near_radiator=row.near_radiator,
        outdoor=row.outdoor,
        rain_exposed=row.rain_exposed,
        status=row.status,
        new_to_home_on=row.new_to_home_on,
        added_by=MemberId(row.added_by),
        added_at=row.added_at,
        archived_at=row.archived_at,
        revision=row.revision,
        care_state_revision=row.care_state_revision,
        placement=None if placement is None else placement_of(placement),
    )
