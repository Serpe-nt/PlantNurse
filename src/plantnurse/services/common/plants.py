"""Plant-row helpers for T14, all inside the caller's transaction (services.md rule 5).

Each revision rises at most once per call and plant: a second bump in the same transaction changes
nothing and returns the value the first one wrote.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from plantnurse.db.models.services import PlantRow
from plantnurse.domain.enums import PlantStatus, PotSize
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import PlantId
from plantnurse.domain.presets import POT_DIAMETER_CM
from plantnurse.services.common.uow import Tx

# largest accepted value per size field, cm (owner decision 2026-12-12; services.md Inventory rule 4)
MAX_SIZE_CM = {"pot_diameter_cm": 200.0, "pot_height_cm": 200.0, "plant_height_cm": 1000.0}


def check_sizes(values: Mapping[str, Any]) -> None:
    """Each given size is finite and above 0 and at most its maximum (None is allowed: it clears)."""
    for name, maximum in MAX_SIZE_CM.items():
        value = values.get(name)
        if value is not None and not (0 < value <= maximum):  # False for nan and inf too
            raise ValidationFailed(name, "out_of_range")


def nearest_pot_size(diameter_cm: float) -> PotSize:
    """The size whose nominal diameter is nearest; a tie goes to the larger (domain.md section 5)."""
    return min(
        POT_DIAMETER_CM, key=lambda s: (abs(POT_DIAMETER_CM[s] - diameter_cm), -POT_DIAMETER_CM[s])
    )


async def lock_plant(tx: Tx, plant_id: PlantId) -> PlantRow:
    """The plant row, read inside the write transaction (SQLite holds the write lock from its
    start, so the row cannot change under the caller). NotFound for an unknown plant."""
    row = await tx.session.get(PlantRow, plant_id)
    if row is None:
        raise NotFound("plant", plant_id)
    return row


async def bump_plant_revision(tx: Tx, plant_id: PlantId) -> int:
    """Raise Plant.revision (species, status, room or position, archive); returns the new value."""
    row = await lock_plant(tx, plant_id)
    if plant_id not in tx.plants_bumped:
        tx.plants_bumped.add(plant_id)
        row.revision += 1
        await tx.session.flush()
    return row.revision


async def bump_care_state_revision(tx: Tx, plant_id: PlantId) -> int:
    """Raise Plant.care_state_revision (a care entry, reading, void, occurrence resolution);
    returns the new value. Never touches Plant.revision."""
    row = await lock_plant(tx, plant_id)
    if plant_id not in tx.care_bumped:
        tx.care_bumped.add(plant_id)
        row.care_state_revision += 1
        await tx.session.flush()
    return row.care_state_revision


async def set_plant_status(
    tx: Tx, plant_id: PlantId, status: PlantStatus
) -> tuple[PlantStatus, PlantStatus]:
    """Write the status and, when it changed, raise the plant revision. Returns (old, new)."""
    row = await lock_plant(tx, plant_id)
    old = row.status
    if old is not status:
        row.status = status
        await tx.session.flush()
        await bump_plant_revision(tx, plant_id)
    return old, status
