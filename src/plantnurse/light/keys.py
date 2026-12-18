"""Content keys: geometry hashes and table keys. Same geometry gives the same hash; the model and
constants versions travel beside it, so a formula or constant change changes the key but not
the geometry hash."""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

from plantnurse.light import constants as C
from plantnurse.light.frame import PlantPosition, Room, Window


def to_mm(value: float) -> int:
    """Integer millimetres, half to even (2.11 rule 1). A finite value too large for value * 1000
    is already a whole number of metres, so it is scaled as an exact integer instead of failing."""
    try:
        return round(value * 1000)
    except OverflowError:
        if not math.isfinite(value):
            raise
        return int(value) * 1000


def _cdeg(value: float) -> int:
    return round(value * 100)


def window_payload(w: Window) -> dict[str, Any]:
    return {
        "wall": w.wall.value,
        "offset": to_mm(w.offset_m),
        "width": to_mm(w.width_m),
        "height": to_mm(w.height_m),
        "sill": to_mm(w.sill_m),
        "reveal": to_mm(w.reveal_m),
        "glazing": w.glazing.value,
        "glazed": round(w.glazed_fraction * 1000),
        "obstruction": [_cdeg(e) for e in w.obstruction_deg],
        "overhang": (
            [to_mm(w.overhang.depth_m), to_mm(w.overhang.height_m)] if w.overhang else None
        ),
    }


def room_payload(room: Room) -> dict[str, Any]:
    windows = sorted(
        (window_payload(w) for w in room.windows), key=lambda p: json.dumps(p, sort_keys=True)
    )
    return {
        "width": to_mm(room.width_m),
        "depth": to_mm(room.depth_m),
        "height": to_mm(room.height_m),
        "rotation": _cdeg(room.rotation_deg) % 36000,
        "wall_reflectance": round(room.wall_reflectance * 1000),
        "windows": windows,
    }


def digest(payload: Any) -> str:
    """SHA-256 of canonical JSON: sorted keys, no spaces."""
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def room_hash(room: Room) -> str:
    """Geometry hash of a room and all its windows."""
    return digest({"room": room_payload(room)})


def plant_hash(room: Room, position: PlantPosition) -> str:
    """Geometry hash of a plant: its position, canopy and its room's geometry."""
    return digest(
        {
            "room": room_payload(room),
            "plant": [
                to_mm(position.x_m),
                to_mm(position.y_m),
                to_mm(position.canopy_height_m),
                to_mm(position.canopy_width_m),
            ],
        }
    )


def table_key(geometry_hash: str) -> tuple[str, str]:
    """(geometry hash, model key): the storage key of a table (`light_tables`)."""
    return geometry_hash, C.model_key()
