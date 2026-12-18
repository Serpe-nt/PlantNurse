"""Request and response models of the room, placement and outdoor endpoints (web-api.md 10.6-10.10).

Lengths are rounded to the millimetre before they are validated (web-api.md 8.3). The fit rule itself
lives in plantnurse.domain.light_weather; this module only calls it and names the failing request field.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from plantnurse.domain import limits
from plantnurse.domain.enums import (
    GlazingPreset,
    HeightPreset,
    HeightSource,
    ObstructionPreset,
    Railing,
    RoomKind,
    Wall,
    WallReflectance,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import PlantId, RoomId, WindowId
from plantnurse.domain.light_weather import (
    RoomFrame,
    WindowFrame,
    validate_position,
    validate_room_geometry,
)
from plantnurse.domain.presets import DEFAULT_CANOPY_WIDTH_M, obstruction_profile
from plantnurse.domain.services import (
    ObstructionProfile,
    OutdoorSetup,
    Overhang,
    Placement,
    Plant,
    Room,
    RoomGeometry,
    Window,
    WindowInput,
)
from plantnurse.web.models import ID_BOUND, REVISION_BOUND, PlantRef

WALL_ORDER = (Wall.A, Wall.B, Wall.C, Wall.D)
OUTDOOR_FIELDS = (
    "slab_above",
    "slab_height_m",
    "slab_depth_m",
    "railing",
    "railing_height_m",
    "railing_distance_m",
)
PLACEMENTS_MAX = 100  # one request places at most this many plants (web-api.md 10.9)
OBSTRUCTION_SECTORS = 24


def round_mm(value: float) -> float:
    return round(value, 3)


Mm = Annotated[float, AfterValidator(round_mm)]
Positive = Annotated[Mm, Field(gt=0)]
NonNegative = Annotated[Mm, Field(ge=0)]
Elevation = Annotated[float, Field(ge=0, le=90)]


class _In(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class _Out(BaseModel):
    model_config = ConfigDict(frozen=True)


# -- requests -----------------------------------------------------------------------------------


class ObstructionIn(_In):
    preset: ObstructionPreset | None = None
    elevations: Annotated[tuple[Elevation, ...], Field(min_length=24, max_length=24)] | None = None

    @model_validator(mode="after")
    def _exactly_one(self) -> ObstructionIn:
        # web-api.md 7 rule 2: a request-model rule reports pydantic's type, here value_error
        if (self.preset is None) == (self.elevations is None):
            raise ValueError("give exactly one of preset and elevations")
        return self


class WindowIn(_In):
    window_id: Annotated[WindowId, ID_BOUND] | None = None
    wall: Wall
    offset_m: NonNegative
    width_m: Positive
    height_m: Positive
    sill_m: NonNegative
    reveal_depth_m: Annotated[Mm, Field(ge=0, le=1)] = 0.2
    glazing: GlazingPreset = GlazingPreset.double
    glazed_fraction: Annotated[float, Field(gt=0, le=1)] = 0.75
    opens_for_airing: bool = False
    obstruction: ObstructionIn = ObstructionIn(preset=ObstructionPreset.open_sky)
    overhang_depth_m: Positive | None = None
    overhang_height_m: Positive | None = None

    @model_validator(mode="after")
    def _overhang_pair(self) -> WindowIn:
        if (self.overhang_depth_m is None) != (self.overhang_height_m is None):
            raise ValueError("give both overhang fields or neither")
        return self


class OutdoorFieldsIn(_In):
    slab_above: bool | None = None
    slab_height_m: Positive | None = None
    slab_depth_m: Positive | None = None
    railing: Railing | None = None
    railing_height_m: Positive | None = None
    railing_distance_m: Positive | None = None


class RoomGeometryIn(OutdoorFieldsIn):
    name: Annotated[str, Field(min_length=1, max_length=limits.ROOM_NAME)]
    kind: RoomKind
    width_m: Positive
    depth_m: Positive
    height_m: Positive
    rotation_deg: Annotated[float, Field(ge=0, lt=360)]
    wall_reflectance: WallReflectance
    windows: tuple[WindowIn, ...]


class RoomSaveIn(_In):
    expected_revision: Annotated[int, REVISION_BOUND]
    room: RoomGeometryIn


class PlacementIn(_In):
    plant_id: Annotated[PlantId, ID_BOUND]
    x_m: Mm
    y_m: Mm
    height_preset: HeightPreset | None = None  # None keeps the current height and its source
    canopy_height_m: Positive | None = None
    canopy_width_m: Positive | None = None


def _each_plant_once(placements: tuple[PlacementIn, ...]) -> tuple[PlacementIn, ...]:
    if len({p.plant_id for p in placements}) != len(placements):
        raise ValueError("each plant at most once")
    return placements


class PlacementsIn(_In):
    placements: Annotated[
        tuple[PlacementIn, ...],
        Field(min_length=1, max_length=PLACEMENTS_MAX),
        AfterValidator(_each_plant_once),
    ]


class OutdoorSpotIn(_In):
    expected_room_revision: Annotated[int, REVISION_BOUND]
    facing_deg: Annotated[float, Field(ge=0, lt=360)]
    distance_m: Positive
    canopy_height_m: Positive | None = None  # None keeps the current height and its source
    slab_above: bool
    slab_height_m: Positive | None = None
    slab_depth_m: Positive | None = None
    railing: Railing
    railing_height_m: Positive | None = None
    railing_distance_m: Positive | None = None


# -- responses ----------------------------------------------------------------------------------


class RoomListItem(_Out):
    room_id: RoomId
    name: str
    kind: RoomKind
    rotation_deg: float
    revision: int
    plant_count: int
    plants: tuple[PlantRef, ...]


class RoomsOut(_Out):
    rooms: tuple[RoomListItem, ...]


class ObstructionOut(_Out):
    elevations: tuple[float, ...]
    preset: ObstructionPreset | None  # null: a custom profile


class WindowOut(_Out):
    window_id: WindowId
    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    reveal_depth_m: float
    glazing: GlazingPreset
    glazed_fraction: float
    opens_for_airing: bool
    obstruction: ObstructionOut
    overhang_depth_m: float | None
    overhang_height_m: float | None


class PlacedPlant(_Out):
    plant: PlantRef
    x_m: float | None
    y_m: float | None
    canopy_height_m: float
    height_preset: HeightPreset
    height_source: HeightSource
    height_is_estimate: bool
    canopy_width_m: float | None
    width_is_estimate: bool
    window_id: WindowId | None
    effective_from: datetime


class RoomOut(_Out):
    room_id: RoomId
    revision: int
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    wall_reflectance: WallReflectance
    slab_above: bool | None
    slab_height_m: float | None
    slab_depth_m: float | None
    railing: Railing | None
    railing_height_m: float | None
    railing_distance_m: float | None
    windows: tuple[WindowOut, ...]
    plants: tuple[PlacedPlant, ...]


class OutdoorSpotOut(_Out):
    plant_id: PlantId
    room_id: RoomId
    room_name: str
    room_revision: int
    facing_deg: float
    distance_m: float
    canopy_height_m: float
    height_is_estimate: bool
    slab_above: bool
    slab_height_m: float | None
    slab_depth_m: float | None
    railing: Railing
    railing_height_m: float | None
    railing_distance_m: float | None
    shared_with: tuple[PlantRef, ...]


# -- building responses -------------------------------------------------------------------------


def plant_ref(plant: Plant) -> PlantRef:
    return PlantRef(plant_id=plant.id, nickname=plant.nickname, status=plant.status)


def _by_nickname(plants: Sequence[Plant]) -> list[Plant]:
    return sorted(plants, key=lambda p: (p.nickname.casefold(), p.id))


def room_list_item(room: Room, plants: Sequence[Plant]) -> RoomListItem:
    refs = tuple(plant_ref(p) for p in _by_nickname(plants))
    return RoomListItem(
        room_id=room.id,
        name=room.name,
        kind=room.kind,
        rotation_deg=room.rotation_deg,
        revision=room.revision,
        plant_count=len(refs),
        plants=refs,
    )


def rooms_out(rooms: Sequence[Room], plants_of: dict[RoomId, Sequence[Plant]]) -> RoomsOut:
    ordered = sorted(rooms, key=lambda r: (r.name.casefold(), r.id))
    return RoomsOut(rooms=tuple(room_list_item(r, plants_of.get(r.id, ())) for r in ordered))


def _obstruction_out(window: Window, rotation_deg: float) -> ObstructionOut:
    elevations = window.obstruction.elevations_deg
    preset = next(
        (
            p
            for p in ObstructionPreset
            if obstruction_profile(p, rotation_deg, window.wall) == elevations
        ),
        None,
    )
    return ObstructionOut(elevations=elevations, preset=preset)


def _window_out(window: Window, rotation_deg: float) -> WindowOut:
    overhang = window.overhang
    return WindowOut(
        window_id=window.id,
        wall=window.wall,
        offset_m=window.offset_m,
        width_m=window.width_m,
        height_m=window.height_m,
        sill_m=window.sill_m,
        reveal_depth_m=window.reveal_depth_m,
        glazing=window.glazing,
        glazed_fraction=window.glazed_fraction,
        opens_for_airing=window.opens_for_airing,
        obstruction=_obstruction_out(window, rotation_deg),
        overhang_depth_m=overhang.depth_m if overhang else None,
        overhang_height_m=overhang.height_m if overhang else None,
    )


def _placed(plant: Plant, placement: Placement) -> PlacedPlant:
    width = placement.canopy_width_m
    return PlacedPlant(
        plant=plant_ref(plant),
        x_m=placement.x_m,
        y_m=placement.y_m,
        canopy_height_m=placement.canopy_height_m,
        height_preset=placement.height_preset,
        height_source=placement.height_source,
        height_is_estimate=placement.height_source is HeightSource.default,
        canopy_width_m=DEFAULT_CANOPY_WIDTH_M if width is None else width,
        width_is_estimate=width is None,
        window_id=placement.window_id,
        effective_from=placement.effective_from,
    )


def room_out(room: Room, plants: Sequence[Plant]) -> RoomOut:
    outdoor = room.outdoor
    windows = sorted(room.windows, key=lambda w: (WALL_ORDER.index(w.wall), w.offset_m, w.id))
    return RoomOut(
        room_id=room.id,
        revision=room.revision,
        name=room.name,
        kind=room.kind,
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
        wall_reflectance=room.wall_reflectance,
        slab_above=outdoor.slab_above if outdoor else None,
        slab_height_m=outdoor.slab_height_m if outdoor else None,
        slab_depth_m=outdoor.slab_depth_m if outdoor else None,
        railing=outdoor.railing if outdoor else None,
        railing_height_m=outdoor.railing_height_m if outdoor else None,
        railing_distance_m=outdoor.railing_distance_m if outdoor else None,
        windows=tuple(_window_out(w, room.rotation_deg) for w in windows),
        plants=tuple(
            _placed(p, p.placement) for p in _by_nickname(plants) if p.placement is not None
        ),
    )


# -- naming the failing request field -----------------------------------------------------------

_INVENTORY_ALIASES = {
    "overhang.depth_m": "overhang_depth_m",
    "overhang.height_m": "overhang_height_m",
    "id": "window_id",
}


def request_field(field: str, prefix: str) -> str:
    """ "windows[1].offset_m" under prefix "room" becomes "room.windows.1.offset_m" (web-api.md 7 rule 2).

    Inventory's own codes map too: "outdoor.slab_height_m" is the request's slab_height_m, and a window's
    overhang and id fields carry the request's names."""
    path = re.sub(r"\[(\d+)\]", r".\1", field).removeprefix("outdoor.")
    parts = path.split(".")
    if len(parts) > 2 and parts[0] == "windows":
        parts[2:] = [_INVENTORY_ALIASES.get(".".join(parts[2:]), ".".join(parts[2:]))]
    path = ".".join(parts)
    return f"{prefix}.{path}" if prefix else path


def mapped(error: ValidationFailed, prefix: str) -> ValidationFailed:
    return ValidationFailed(request_field(error.field, prefix), error.reason)


# -- validation ---------------------------------------------------------------------------------


def frame_of(room: Room | RoomGeometryIn) -> RoomFrame:
    return RoomFrame(
        width_m=room.width_m,
        depth_m=room.depth_m,
        height_m=room.height_m,
        rotation_deg=room.rotation_deg,
    )


def outdoor_setup(fields: OutdoorFieldsIn | OutdoorSpotIn, prefix: str) -> OutdoorSetup:
    """The outdoor answers as an OutdoorSetup, or 422 outdoor_fields_required (web-api.md 10.8 rule 1)."""

    def path(name: str) -> str:
        return f"{prefix}.{name}" if prefix else name

    if fields.slab_above is None:
        raise ValidationFailed(path("slab_above"), "outdoor_fields_required")
    if fields.railing is None:
        raise ValidationFailed(path("railing"), "outdoor_fields_required")
    if fields.slab_above:
        for name in ("slab_height_m", "slab_depth_m"):
            if getattr(fields, name) is None:
                raise ValidationFailed(path(name), "outdoor_fields_required")
    if fields.railing is not Railing.none:
        for name in ("railing_height_m", "railing_distance_m"):
            if getattr(fields, name) is None:
                raise ValidationFailed(path(name), "outdoor_fields_required")
    given = {
        name: getattr(fields, name) for name in OUTDOOR_FIELDS if getattr(fields, name) is not None
    }
    return OutdoorSetup(**given)


def _window_inputs(room: RoomGeometryIn) -> tuple[WindowInput, ...]:
    inputs: list[WindowInput] = []
    for w in room.windows:
        elevations = w.obstruction.elevations
        if elevations is None:
            assert w.obstruction.preset is not None
            elevations = obstruction_profile(w.obstruction.preset, room.rotation_deg, w.wall)
        overhang = None
        if w.overhang_depth_m is not None and w.overhang_height_m is not None:
            overhang = Overhang(depth_m=w.overhang_depth_m, height_m=w.overhang_height_m)
        inputs.append(
            WindowInput(
                id=w.window_id,
                wall=w.wall,
                offset_m=w.offset_m,
                width_m=w.width_m,
                height_m=w.height_m,
                sill_m=w.sill_m,
                reveal_depth_m=w.reveal_depth_m,
                glazing=w.glazing,
                glazed_fraction=w.glazed_fraction,
                opens_for_airing=w.opens_for_airing,
                obstruction=ObstructionProfile(elevations_deg=tuple(elevations)),
                overhang=overhang,
            )
        )
    return tuple(inputs)


def _placement_error(frame: RoomFrame, plant: Plant) -> ValidationFailed | None:
    p = plant.placement
    if p is None:
        return None
    try:
        validate_position(frame, p.x_m or 0.0, p.y_m or 0.0, p.canopy_height_m)
    except ValidationFailed as error:
        return error
    return None


def _placements_fit(
    frame: RoomFrame, plants: Sequence[Plant], stored: RoomFrame | None = None
) -> None:
    """Every current placement stays inside the new room (validate_position's bounds and reasons).

    An archived plant already outside the stored room is left alone: 1.0.0 checked only active plants,
    so such a placement can exist, no screen lists it, and refusing every later save for it would
    leave the household with no way out. A save may not strand an archived plant that is inside now."""
    names = {"x_m": "room.width_m", "y_m": "room.depth_m", "canopy_height_m": "room.height_m"}
    for plant in plants:
        if plant.archived_at is not None and stored is not None and _placement_error(stored, plant):
            continue
        error = _placement_error(frame, plant)
        if error is not None:
            raise ValidationFailed(names[error.field], error.reason)


def geometry_from_request(
    stored: Room, body: RoomGeometryIn, placed: Sequence[Plant]
) -> RoomGeometry:
    """Validate a room save as web-api.md 10.8 rule 1 orders it; return what Inventory saves."""
    if body.kind is not stored.kind:
        raise ValidationFailed("room.kind", "kind_changed")
    windows = _window_inputs(body)
    frame = frame_of(body)
    try:
        validate_room_geometry(
            frame,
            body.kind,
            [
                WindowFrame(
                    wall=w.wall,
                    offset_m=w.offset_m,
                    width_m=w.width_m,
                    height_m=w.height_m,
                    sill_m=w.sill_m,
                    reveal_depth_m=w.reveal_depth_m,
                )
                for w in windows
            ],
        )
    except ValidationFailed as error:
        raise mapped(error, "room") from None
    setup: OutdoorSetup | None = None
    if body.kind is RoomKind.outdoor:
        setup = outdoor_setup(body, "room")
    else:
        for name in OUTDOOR_FIELDS:
            if getattr(body, name) is not None:
                raise ValidationFailed(f"room.{name}", "outdoor_fields_forbidden")
    _placements_fit(frame, placed, frame_of(stored))
    return RoomGeometry(
        name=body.name,
        kind=body.kind,
        width_m=body.width_m,
        depth_m=body.depth_m,
        height_m=body.height_m,
        rotation_deg=body.rotation_deg,
        wall_reflectance=body.wall_reflectance,
        outdoor=setup,
        windows=windows,
    )


def check_placements(room: Room, body: PlacementsIn, plants: Mapping[PlantId, Plant]) -> None:
    """Validate a placements request against this room (web-api.md 10.9 rule 2).

    An entry without a height_preset keeps the plant's current height, and that height is checked as a
    given one would be."""
    frame = frame_of(room)
    for i, p in enumerate(body.placements):
        height = 0.0  # a preset's height is the service's to set; only an exact one is checked here
        if p.height_preset is HeightPreset.exact:
            if p.canopy_height_m is None:
                raise ValidationFailed(f"placements.{i}.canopy_height_m", "exact_height_required")
            height = p.canopy_height_m
        elif p.height_preset is None:
            kept = plants[p.plant_id].placement
            height = kept.canopy_height_m if kept else 0.0
        try:
            validate_position(frame, p.x_m, p.y_m, height)
        except ValidationFailed as error:
            raise ValidationFailed(f"placements.{i}.{error.field}", error.reason) from None


def same_placement(current: Placement | None, room_id: RoomId, p: PlacementIn) -> bool:
    """True when the request repeats the plant's current placement, so nothing new is written.

    No canopy_width_m keeps the stored width, so it always matches. No height_preset means the height is not
    part of the request. A preset entry matches only a placement
    whose height was chosen: a default estimate is not the preset it names."""
    if (
        current is None
        or current.room_id != room_id
        or current.x_m != p.x_m
        or current.y_m != p.y_m
        or (p.canopy_width_m is not None and current.canopy_width_m != p.canopy_width_m)
    ):
        return False
    if p.height_preset is None:
        return True
    if p.height_preset is HeightPreset.exact:
        return (
            current.height_preset is p.height_preset
            and current.canopy_height_m == p.canopy_height_m
        )
    return (
        current.height_preset is p.height_preset
        and current.height_source is not HeightSource.default
    )
