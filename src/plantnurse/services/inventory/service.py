"""Inventory: rooms, windows, plants, dated placements, lazy facts (services.md Inventory)."""

from __future__ import annotations

import math
import unicodedata
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.db.models.services import (
    MessagePlantRow,
    PhotoAttachmentRow,
    PlantFactRow,
    PlantPlacementRow,
    PlantRow,
    RoomRow,
    WindowRow,
)
from plantnurse.domain import events as ev
from plantnurse.domain import limits
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import (
    ActorKind,
    Compass8,
    FactState,
    GrowingMedium,
    HeightPreset,
    HeightSource,
    LazyFact,
    ObstructionPreset,
    PlantStatus,
    Railing,
    RoomKind,
    RoomSizePreset,
    SpotDistance,
    SpotSide,
    Wall,
    WindowSizePreset,
)
from plantnurse.domain.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import (
    MemberId,
    OccurrenceId,
    PlantId,
    RoomId,
    SpeciesKey,
    WindowId,
)
from plantnurse.domain.light_weather import validate_position
from plantnurse.domain.presets import (
    COMPASS8_AZIMUTH,
    DEFAULT_CANOPY_HEIGHT_M,
    OUTDOOR_FIRST_PLACEMENT_CANOPY_M,
    OUTDOOR_FIRST_PLACEMENT_Y_M,
    QUICK_OUTDOOR_SIZE,
    ROOM_SIZES,
    WINDOW_SIZES,
    obstruction_profile,
)
from plantnurse.domain.services import (
    NewPlant,
    ObstructionProfile,
    OutdoorSetup,
    Placement,
    PlacementInput,
    Plant,
    PlantDefaults,
    PlantFactsUpdate,
    Room,
    RoomGeometry,
    WindowDistance,
    WindowInput,
)
from plantnurse.services.common.blobs import ReleasedBlob, release_if_unused
from plantnurse.services.common.constants import (
    FUTURE_SLACK,
    LAZY_FACT_ORDER,
    PLANT_NUMBER_PREFIX,
    SPECIES_CONFIDENCE_RANGE,
)
from plantnurse.services.common.hooks import IntakeAnswer, LifecycleHooks
from plantnurse.services.common.permissions import (
    may_edit_plant_facts,
    require_admin,
    require_member,
)
from plantnurse.services.common.plants import (
    bump_plant_revision,
    check_sizes,
    lock_plant,
    nearest_pot_size,
)
from plantnurse.services.common.uow import Tx, UnitOfWork
from plantnurse.services.inventory import geometry as geo
from plantnurse.services.inventory.mapping import placement_of, plant_of, room_of

_FACT_OF_FIELD: Mapping[str, LazyFact] = {
    "medium": LazyFact.medium,
    "pot_size": LazyFact.pot,
    "pot_diameter_cm": LazyFact.pot,
    "pot_height_cm": LazyFact.pot,  # plant_height_cm answers no fact (the height fact is set_height's)
    "pot_material": LazyFact.pot,
    "drainage": LazyFact.pot,
    "saucer": LazyFact.pot,
    "new_to_home_on": LazyFact.new_to_home,
}
_SIZE_FIELDS = frozenset({"plant_height_cm", "pot_height_cm", "pot_diameter_cm", "pot_size"})
_REQUIRED_FIELDS = (
    "medium",
    "pot_size",
    "pot_material",
    "drainage",
    "near_radiator",
    "rain_exposed",
)


def _has_visible_char(text: str) -> bool:
    """True when a person can see something in the text: not only whitespace, zero-width or control
    characters (the bot's typed_name rule)."""
    return any(not c.isspace() and unicodedata.category(c) not in ("Cf", "Cc") for c in text)


def _ordered(facts: Collection[LazyFact]) -> tuple[LazyFact, ...]:
    return tuple(f for f in LAZY_FACT_ORDER if f in facts)


class InventoryService:
    def __init__(self, uow: UnitOfWork, hooks: LifecycleHooks, photos_dir: Path) -> None:
        self._uow = uow
        self._hooks = hooks
        self._photos_dir = photos_dir

    # -- loading ---------------------------------------------------------------------------------

    async def _rooms(self, session: AsyncSession, room_id: int | None = None) -> list[Room]:
        stmt = select(RoomRow).order_by(RoomRow.id)
        wstmt = select(WindowRow).order_by(WindowRow.id)
        if room_id is not None:
            stmt = stmt.where(RoomRow.id == room_id)
            wstmt = wstmt.where(WindowRow.room_id == room_id)
        windows: dict[int, list[WindowRow]] = {}
        for w in (await session.execute(wstmt)).scalars():
            windows.setdefault(w.room_id, []).append(w)
        rows = (await session.execute(stmt)).scalars().all()
        return [room_of(r, windows.get(r.id, [])) for r in rows]

    async def _room(self, session: AsyncSession, room_id: int) -> Room:
        found = await self._rooms(session, room_id)
        if not found:
            raise NotFound("room", room_id)
        return found[0]

    @staticmethod
    async def _placement_rows(
        session: AsyncSession, plant_ids: Collection[int] | None
    ) -> dict[int, list[PlantPlacementRow]]:
        """Every placement of the given plants (all when None), oldest first per plant."""
        stmt = select(PlantPlacementRow).order_by(
            PlantPlacementRow.plant_id, PlantPlacementRow.effective_from, PlantPlacementRow.id
        )
        if plant_ids is not None:
            stmt = stmt.where(PlantPlacementRow.plant_id.in_(list(plant_ids)))
        out: dict[int, list[PlantPlacementRow]] = {}
        for row in (await session.execute(stmt)).scalars():
            out.setdefault(row.plant_id, []).append(row)
        return out

    async def _current(self, session: AsyncSession, plant_id: int) -> PlantPlacementRow:
        rows = (await self._placement_rows(session, [plant_id])).get(plant_id)
        if not rows:
            raise NotFound("placement", plant_id)
        return rows[-1]

    async def _plant_dto(self, session: AsyncSession, row: PlantRow) -> Plant:
        rows = (await self._placement_rows(session, [row.id])).get(row.id)
        return plant_of(row, rows[-1] if rows else None)

    async def _plant_row(self, session: AsyncSession, plant_id: int) -> PlantRow:
        row = await session.get(PlantRow, plant_id)
        if row is None:
            raise NotFound("plant", plant_id)
        return row

    # -- rooms -----------------------------------------------------------------------------------

    async def rooms(self) -> tuple[Room, ...]:
        async with self._uow.session() as session:
            return tuple(await self._rooms(session))

    async def room(self, room_id: RoomId) -> Room:
        async with self._uow.session() as session:
            return await self._room(session, room_id)

    @staticmethod
    def _check_name(name: str) -> str:
        name = name.strip()
        if not name:
            raise ValidationFailed("name", "empty")
        if len(name) > limits.ROOM_NAME:
            raise ValidationFailed("name", "too_long")
        return name

    @staticmethod
    def _fill_room(row: RoomRow, g: RoomGeometry, name: str) -> None:
        row.name = name
        row.kind = g.kind
        row.width_m = g.width_m
        row.depth_m = g.depth_m
        row.height_m = g.height_m
        row.rotation_deg = g.rotation_deg
        row.wall_reflectance = g.wall_reflectance
        o = g.outdoor
        row.slab_above = None if o is None else o.slab_above
        row.slab_height_m = None if o is None else o.slab_height_m
        row.slab_depth_m = None if o is None else o.slab_depth_m
        row.railing = None if o is None else o.railing
        row.railing_height_m = None if o is None else o.railing_height_m
        row.railing_distance_m = None if o is None else o.railing_distance_m

    @staticmethod
    def _fill_window(row: WindowRow, w: WindowInput) -> None:
        row.wall = w.wall
        row.offset_m = w.offset_m
        row.width_m = w.width_m
        row.height_m = w.height_m
        row.sill_m = w.sill_m
        row.reveal_depth_m = w.reveal_depth_m
        row.glazing = w.glazing
        row.glazed_fraction = w.glazed_fraction
        row.opens_for_airing = w.opens_for_airing
        row.obstruction = list(w.obstruction.elevations_deg)
        row.overhang_depth_m = None if w.overhang is None else w.overhang.depth_m
        row.overhang_height_m = None if w.overhang is None else w.overhang.height_m

    async def _insert_room(self, tx: Tx, g: RoomGeometry) -> Room:
        name = self._check_name(g.name)
        geo.check_geometry(g, set())
        row = RoomRow(revision=1, created_at=tx.now)
        self._fill_room(row, g, name)
        tx.session.add(row)
        await tx.session.flush()
        for w in g.windows:
            wrow = WindowRow(room_id=row.id)
            self._fill_window(wrow, w)
            tx.session.add(wrow)
        await tx.session.flush()
        await tx.emit(ev.RoomCreatedEvent, room_id=row.id)
        return await self._room(tx.session, row.id)

    async def create_room(self, actor: Actor, geometry: RoomGeometry) -> Room:
        require_admin(actor, "create_room")
        async with self._uow.transaction() as tx:
            return await self._insert_room(tx, geometry)

    async def quick_room(
        self,
        actor: Actor,
        name: str,
        facing: Compass8,
        *,
        size: RoomSizePreset = RoomSizePreset.medium,
        window: WindowSizePreset,
        obstruction: ObstructionPreset,
    ) -> Room:
        require_admin(actor, "quick_room")
        rotation = COMPASS8_AZIMUTH[facing]
        sz = ROOM_SIZES[size]
        ws = WINDOW_SIZES[window]
        spec = WindowInput(
            wall=Wall.A,
            offset_m=(sz.width_m - ws.width_m) / 2,
            width_m=ws.width_m,
            height_m=ws.height_m,
            sill_m=ws.sill_m,
            obstruction=ObstructionProfile(
                elevations_deg=obstruction_profile(obstruction, rotation, Wall.A)
            ),
        )
        geometry = RoomGeometry(
            name=name,
            kind=RoomKind.indoor,
            width_m=sz.width_m,
            depth_m=sz.depth_m,
            height_m=sz.height_m,
            rotation_deg=rotation,
            windows=(spec,),
        )
        async with self._uow.transaction() as tx:
            return await self._insert_room(tx, geometry)

    async def quick_outdoor(
        self, actor: Actor, name: str, facing: Compass8, slab_above: bool, railing: Railing
    ) -> Room:
        require_admin(actor, "quick_outdoor")
        size = QUICK_OUTDOOR_SIZE
        geometry = RoomGeometry(
            name=name,
            kind=RoomKind.outdoor,
            width_m=size.width_m,
            depth_m=size.depth_m,
            height_m=size.height_m,
            rotation_deg=COMPASS8_AZIMUTH[facing],
            outdoor=OutdoorSetup(slab_above=slab_above, railing=railing),
        )
        async with self._uow.transaction() as tx:
            return await self._insert_room(tx, geometry)

    async def save_room(
        self, actor: Actor, room_id: RoomId, expected_revision: int, geometry: RoomGeometry
    ) -> Room:
        require_admin(actor, "save_room")
        async with self._uow.transaction() as tx:
            row = await tx.session.get(RoomRow, room_id)
            if row is None:
                raise NotFound("room", room_id)
            old = await self._room(tx.session, room_id)
            if row.revision != expected_revision:
                raise Conflict("room_revision", current=old)
            name = self._check_name(geometry.name)
            geo.check_geometry(geometry, {w.id for w in old.windows})
            existing = {
                w.id: w
                for w in (
                    await tx.session.execute(select(WindowRow).where(WindowRow.room_id == room_id))
                ).scalars()
            }
            keep: set[int] = set()
            for w in geometry.windows:
                if w.id is not None:
                    self._fill_window(existing[w.id], w)
                    keep.add(w.id)
                else:
                    wrow = WindowRow(room_id=room_id)
                    self._fill_window(wrow, w)
                    tx.session.add(wrow)
            removed = tuple(sorted(WindowId(i) for i in existing if i not in keep))
            for (
                i
            ) in removed:  # placements that named it keep their position; the FK nulls window_id
                await tx.session.delete(existing[i])
            self._fill_room(row, geometry, name)
            row.revision += 1
            await tx.session.flush()
            await self._sync_outdoor_flags(tx, row)
            await tx.emit(
                ev.RoomChangedEvent,
                room_id=room_id,
                revision=row.revision,
                removed_window_ids=removed,
            )
            return await self._room(tx.session, room_id)

    async def _sync_outdoor_flags(self, tx: Tx, room: RoomRow) -> None:
        """A plant's outdoor flag follows the kind of the room it stands in."""
        placements = await self._placement_rows(tx.session, None)
        for plant_id, rows in placements.items():
            if rows[-1].room_id == room.id:
                plant = await tx.session.get(PlantRow, plant_id)
                if plant is not None:
                    plant.outdoor = room.kind is RoomKind.outdoor
        await tx.session.flush()

    # -- plants: reads ---------------------------------------------------------------------------

    async def plants(
        self, *, room_id: RoomId | None = None, include_archived: bool = False
    ) -> tuple[Plant, ...]:
        stmt = select(PlantRow)
        if not include_archived:
            stmt = stmt.where(PlantRow.archived_at.is_(None))
        async with self._uow.session() as session:
            rows = (await session.execute(stmt)).scalars().all()
            placements = await self._placement_rows(session, [r.id for r in rows])
            room_names = {r.id: r.name for r in (await session.execute(select(RoomRow))).scalars()}
        plants = [plant_of(r, placements[r.id][-1] if placements.get(r.id) else None) for r in rows]
        if room_id is not None:
            plants = [
                p for p in plants if p.placement is not None and p.placement.room_id == room_id
            ]

        def key(p: Plant) -> tuple[str, str, int]:
            name = room_names.get(p.placement.room_id, "") if p.placement else ""
            return (name, p.nickname, p.id)

        return tuple(sorted(plants, key=key))

    async def plant(self, plant_id: PlantId) -> Plant:
        async with self._uow.session() as session:
            return await self._plant_dto(session, await self._plant_row(session, plant_id))

    async def plants_in_room(self, room_id: RoomId) -> tuple[Plant, ...]:
        return await self.plants(room_id=room_id)

    async def geometry_hash(self, plant_id: PlantId) -> str:
        """SHA-256 of the canonical JSON of the plant's room, windows and current placement."""
        async with self._uow.session() as session:
            await self._plant_row(session, plant_id)
            current = placement_of(await self._current(session, plant_id))
            return geo.geometry_hash(await self._room(session, current.room_id), current)

    # -- plants: create and facts ----------------------------------------------------------------

    async def create_plant(self, actor: Actor, new: NewPlant) -> Plant:
        require_member(actor, "create_plant")
        assert actor.member_id is not None
        if new.species_confidence is not None and not (
            SPECIES_CONFIDENCE_RANGE[0] <= new.species_confidence <= SPECIES_CONFIDENCE_RANGE[1]
        ):
            raise ValidationFailed("species_confidence", "out_of_range")
        check_sizes(new.model_dump())
        pot_size = new.pot_size
        if new.pot_diameter_cm is not None and "pot_size" not in new.model_fields_set:
            pot_size = nearest_pot_size(new.pot_diameter_cm)
        async with self._uow.transaction() as tx:
            room_row = await tx.session.get(RoomRow, new.room_id)
            if room_row is None:
                raise NotFound("room", new.room_id)
            nickname = await self._new_nickname(tx.session, new.nickname, new.species_name)
            outdoor = room_row.kind is RoomKind.outdoor
            plant = PlantRow(
                nickname=nickname,
                species_key=new.species_key,
                species_name=new.species_name,
                species_confidence=new.species_confidence,
                species_confirmed=False,
                medium=new.medium,
                pot_size=pot_size,
                pot_diameter_cm=new.pot_diameter_cm,
                pot_height_cm=new.pot_height_cm,
                pot_material=new.pot_material,
                drainage=new.drainage,
                saucer=None,
                plant_height_cm=None,
                near_radiator=new.near_radiator,
                outdoor=outdoor,
                rain_exposed=new.rain_exposed,
                status=PlantStatus.healthy,
                new_to_home_on=new.new_to_home_on,
                added_by=actor.member_id,
                added_at=tx.now,
                revision=1,
                care_state_revision=0,
            )
            tx.session.add(plant)
            await tx.session.flush()
            tx.session.add(
                PlantPlacementRow(
                    plant_id=plant.id,
                    room_id=room_row.id,
                    x_m=room_row.width_m / 2 if outdoor else None,
                    y_m=OUTDOOR_FIRST_PLACEMENT_Y_M if outdoor else None,
                    # nobody entered a height: an estimate, flagged by height_source default
                    canopy_height_m=OUTDOOR_FIRST_PLACEMENT_CANOPY_M
                    if outdoor
                    else DEFAULT_CANOPY_HEIGHT_M,
                    height_preset=HeightPreset.floor if outdoor else HeightPreset.table,
                    height_source=HeightSource.default,
                    canopy_width_m=None,
                    effective_from=tx.now,
                    recorded_at=tx.now,
                    recorded_by=actor.member_id,
                )
            )
            given: set[LazyFact] = set()  # facts the new plant already carries are answered
            if new.medium is not GrowingMedium.unknown:
                given.add(LazyFact.medium)
            if (
                pot_size.value != "unknown"
                or new.pot_material.value != "unknown"
                or new.pot_diameter_cm is not None
                or new.pot_height_cm is not None
            ):
                given.add(LazyFact.pot)
            if new.drainage.value != "unknown":
                given.add(LazyFact.pot)
            if new.new_to_home_on is not None:
                given.add(LazyFact.new_to_home)
            for fact in _ordered(given):
                tx.session.add(
                    PlantFactRow(
                        plant_id=plant.id, fact=fact, state=FactState.answered, updated_at=tx.now
                    )
                )
            await tx.session.flush()
            await tx.emit(
                ev.PlantCreatedEvent,
                plant_id=plant.id,
                room_id=room_row.id,
                added_by=actor.member_id,
            )
            return await self._plant_dto(tx.session, plant)

    async def _new_nickname(
        self, session: AsyncSession, nickname: str | None, species_name: str | None
    ) -> str:
        if nickname is not None:
            nickname = nickname.strip()
            if not _has_visible_char(nickname):
                raise ValidationFailed("nickname", "empty")
            if len(nickname) > limits.PLANT_NICKNAME:
                raise ValidationFailed("nickname", "too_long")
            return nickname
        if species_name and species_name.strip():
            return species_name.strip()[: limits.PLANT_NICKNAME]
        used = 0  # "Plant <n>": n is one more than the highest number any plant has used
        for name in (await session.execute(select(PlantRow.nickname))).scalars():
            rest = name[len(PLANT_NUMBER_PREFIX) :]
            # isdecimal, not isdigit: "²" and "①" pass isdigit and then break int()
            if name.startswith(PLANT_NUMBER_PREFIX) and rest.isascii() and rest.isdecimal():
                used = max(used, int(rest))
        return f"{PLANT_NUMBER_PREFIX}{used + 1}"

    async def last_plant_defaults(self, member_id: MemberId) -> PlantDefaults | None:
        stmt = (
            select(PlantRow)
            .where(PlantRow.added_by == member_id)
            .order_by(PlantRow.added_at.desc(), PlantRow.id.desc())
            .limit(1)
        )
        async with self._uow.session() as session:
            row = (await session.execute(stmt)).scalars().first()
            if row is None:
                return None
            placement = await self._current(session, row.id)
        return PlantDefaults(
            room_id=RoomId(placement.room_id),
            medium=row.medium,
            pot_size=row.pot_size,
            pot_diameter_cm=row.pot_diameter_cm,
            pot_height_cm=row.pot_height_cm,
            pot_material=row.pot_material,
            drainage=row.drainage,
        )

    async def _require_fact_edit(
        self,
        tx: Tx,
        actor: Actor,
        plant: PlantRow,
        operation: str,
        *,
        facts: Collection[LazyFact],
        occurrence_id: OccurrenceId | None,
    ) -> None:
        """The admin; a helper on a plant they added within 24 hours; or a helper answering an
        open intake question for that fact (services.md Inventory rule 3)."""
        if actor.kind is ActorKind.admin:
            return
        if actor.kind is ActorKind.helper:
            if may_edit_plant_facts(actor, MemberId(plant.added_by), plant.added_at, tx.now):
                return
            intake = self._hooks.intake
            if (
                occurrence_id is not None
                and facts
                and intake is not None
                and all(  # every fact the call touches must be one the question asks for
                    [await intake.matches(tx, PlantId(plant.id), {f}, occurrence_id) for f in facts]
                )
            ):
                return
        raise PermissionDenied(operation, actor.kind)

    async def can_edit_facts(self, actor: Actor, plant_id: PlantId) -> bool:
        async with self._uow.session() as session:
            row = await self._plant_row(session, plant_id)
        return may_edit_plant_facts(
            actor, MemberId(row.added_by), row.added_at, self._uow.clock.now()
        )

    @staticmethod
    async def _guarded_state(tx: Tx, plant_id: int, fact: LazyFact, state: FactState) -> FactState:
        """An answer is never downgraded (rule 8): every write of a fact state goes through here."""
        row = await tx.session.get(PlantFactRow, (plant_id, fact))
        return FactState.answered if row is not None and row.state is FactState.answered else state

    async def _answer_facts(
        self,
        tx: Tx,
        actor: Actor,
        plant_id: int,
        facts: Collection[LazyFact],
        state: FactState,
        occurrence_id: OccurrenceId | None,
    ) -> tuple[bool, tuple[OccurrenceId, ...]]:
        """Set each answered fact's row and let T14 resolve the intake question that asked for it.
        Returns (a fact row changed, resolved occurrence IDs)."""
        ordered = _ordered(facts)
        changed = False
        effective = {f: await self._guarded_state(tx, plant_id, f, state) for f in ordered}
        for fact in ordered:
            row = await tx.session.get(PlantFactRow, (plant_id, fact))
            if row is None:
                tx.session.add(
                    PlantFactRow(
                        plant_id=plant_id, fact=fact, state=effective[fact], updated_at=tx.now
                    )
                )
                changed = True
            elif row.state is not effective[fact]:
                row.state = effective[fact]
                row.updated_at = tx.now
                changed = True
        await tx.session.flush()
        resolved: tuple[OccurrenceId, ...] = ()
        if ordered or occurrence_id is not None:
            intake = self._hooks.intake
            if intake is not None:
                resolved = await intake.answer(
                    tx,
                    IntakeAnswer(
                        actor=actor,
                        plant_id=PlantId(plant_id),
                        facts=ordered,
                        state=FactState.answered
                        if ordered and all(s is FactState.answered for s in effective.values())
                        else state,
                        occurrence_id=occurrence_id,
                    ),
                )
            elif occurrence_id is not None:
                raise NotFound("occurrence", occurrence_id)
        return changed, resolved

    async def update_facts(
        self,
        actor: Actor,
        plant_id: PlantId,
        update: PlantFactsUpdate,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> Plant:
        fields = sorted(update.model_fields_set)
        values = {f: getattr(update, f) for f in fields}
        facts = {_FACT_OF_FIELD[f] for f in fields if f in _FACT_OF_FIELD}
        # An intake question grants only the fields of its own fact: any other field in the
        # same call (nickname, another fact) leaves a helper without a right (rule 3).
        grant = facts if all(f in _FACT_OF_FIELD for f in fields) else set()
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            await self._require_fact_edit(
                tx, actor, plant, "update_facts", facts=grant, occurrence_id=occurrence_id
            )
            self._check_fact_values(values)
            if values.get("pot_diameter_cm") is not None and "pot_size" not in values:
                values["pot_size"] = nearest_pot_size(values["pot_diameter_cm"])
                values = dict(sorted(values.items()))  # the event names fields in sorted order
            if (  # an explicit size word wins over a typed diameter that points to another size
                values.get("pot_size") is not None
                and "pot_diameter_cm" not in values
                and plant.pot_diameter_cm is not None
                and nearest_pot_size(plant.pot_diameter_cm) is not values["pot_size"]
            ):
                values["pot_diameter_cm"] = None
                values.setdefault("pot_height_cm", None)
                values = dict(sorted(values.items()))
            changed_fields = []
            for name, value in values.items():
                if name == "nickname":
                    value = value.strip()
                    values[name] = value
                if getattr(plant, name) != value:
                    setattr(plant, name, value)
                    changed_fields.append(name)
            await tx.session.flush()
            fact_changed, resolved = await self._answer_facts(
                tx, actor, plant_id, facts, FactState.answered, occurrence_id
            )
            if not (changed_fields or fact_changed or resolved):
                tx.no_event()
            else:
                await tx.emit(
                    ev.PlantFactsChangedEvent,
                    plant_id=plant_id,
                    fields=tuple(changed_fields),
                    resolved_occurrence_ids=resolved,
                )
            if _SIZE_FIELDS.intersection(changed_fields):
                current = await self._current(tx.session, plant_id)
                room = await self._room(tx.session, current.room_id)
                height = self._stand_height_here(room, plant, current)
                if height is not None and abs(height - current.canopy_height_m) > 1e-9:
                    tx.expected_events += 1  # the placement's own event beside plant_facts_changed
                    await self._add_placement(
                        tx, actor, current, (), room=room, canopy_height_m=height
                    )
            return await self._plant_dto(tx.session, plant)

    @staticmethod
    def _check_fact_values(values: Mapping[str, Any]) -> None:
        for key in _REQUIRED_FIELDS:
            if key in values and values[key] is None:
                raise ValidationFailed(key, "required")
        if "nickname" in values:
            nickname = values["nickname"]
            if nickname is None or not _has_visible_char(nickname):
                raise ValidationFailed("nickname", "empty")
            if len(nickname.strip()) > limits.PLANT_NICKNAME:
                raise ValidationFailed("nickname", "too_long")
        check_sizes(values)

    async def set_species(
        self,
        actor: Actor,
        plant_id: PlantId,
        species_key: SpeciesKey | None,
        species_name: str | None,
        confidence: float | None,
        *,
        confirmed: bool = False,
    ) -> Plant:
        if confidence is not None and not (
            SPECIES_CONFIDENCE_RANGE[0] <= confidence <= SPECIES_CONFIDENCE_RANGE[1]
        ):
            raise ValidationFailed("species_confidence", "out_of_range")
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            if actor.kind is not ActorKind.system and not may_edit_plant_facts(
                actor, MemberId(plant.added_by), plant.added_at, tx.now
            ):
                raise PermissionDenied("set_species", actor.kind)
            previous = plant.species_key
            same = (
                plant.species_key == species_key
                and plant.species_name == species_name
                and plant.species_confidence == confidence
                and plant.species_confirmed == confirmed
            )
            if same:
                tx.no_event()
                return await self._plant_dto(tx.session, plant)
            plant.species_key = species_key
            plant.species_name = species_name
            plant.species_confidence = confidence
            plant.species_confirmed = confirmed
            await tx.session.flush()
            await bump_plant_revision(tx, plant_id)
            await tx.emit(
                ev.SpeciesSetEvent,
                plant_id=plant_id,
                species_key=species_key,
                previous_key=None if previous is None else SpeciesKey(previous),
                confirmed=confirmed,
            )
            return await self._plant_dto(tx.session, plant)

    # -- placements ------------------------------------------------------------------------------

    async def _add_placement(
        self,
        tx: Tx,
        actor: Actor,
        current: PlantPlacementRow,
        resolved: tuple[OccurrenceId, ...],
        *,
        room: Room,
        **changes: Any,
    ) -> PlantPlacementRow:
        """Append a placement that copies the current one except for `changes`; raise the plant
        revision and write placement_changed."""
        new = PlantPlacementRow(
            plant_id=current.plant_id,
            room_id=current.room_id,
            x_m=current.x_m,
            y_m=current.y_m,
            canopy_height_m=current.canopy_height_m,
            height_preset=current.height_preset,
            height_source=current.height_source,
            canopy_width_m=current.canopy_width_m,
            window_id=current.window_id,
            spot_distance=current.spot_distance,
            spot_side=current.spot_side,
            effective_from=max(tx.now, current.effective_from),
            recorded_at=tx.now,
            recorded_by=actor.member_id,
        )
        for name, value in changes.items():
            setattr(new, name, value)
        tx.session.add(new)
        await tx.session.flush()
        await bump_plant_revision(tx, PlantId(current.plant_id))
        await tx.emit(
            ev.PlacementChangedEvent,
            plant_id=current.plant_id,
            placement_id=new.id,
            room_id=new.room_id,
            previous_room_id=current.room_id,
            outdoor=room.kind is RoomKind.outdoor,
            effective_from=new.effective_from,
            resolved_occurrence_ids=resolved,
        )
        return new

    @staticmethod
    def _stand_height_here(room: Room, plant: PlantRow, current: PlantPlacementRow) -> float | None:
        """The canopy height of the current placement recomputed from the plant's sizes."""
        at_window = next((w for w in room.windows if w.id == current.window_id), None)
        position = (
            None if current.x_m is None or current.y_m is None else (current.x_m, current.y_m)
        )
        height = geo.stand_height(
            room,
            plant,
            current.height_preset,
            current.height_source,
            window=at_window,
            position=position,
        )
        if (  # no plant height: what the preset gives (rule 5, clearing)
            height is None
            and plant.plant_height_cm is None
            and current.height_preset is not HeightPreset.exact
            and current.height_source is not HeightSource.default
        ):
            height = geo.preset_height(
                room,
                current.height_preset,
                None,
                field="canopy_height_m",
                window=at_window,
                position=position,
            )
        return height

    async def set_spot(
        self,
        actor: Actor,
        plant_id: PlantId,
        window_id: WindowId | None,
        distance: SpotDistance,
        side: SpotSide,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> Placement:
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            await self._require_fact_edit(
                tx, actor, plant, "set_spot", facts={LazyFact.spot}, occurrence_id=occurrence_id
            )
            current = await self._current(tx.session, plant_id)
            room = await self._room(tx.session, current.room_id)
            changes: dict[str, Any] = {
                "window_id": window_id,
                "spot_distance": distance,
                "spot_side": side,
            }
            if window_id is not None:
                window = next((w for w in room.windows if w.id == window_id), None)
                if window is None:
                    raise ValidationFailed("window_id", "unknown_window")
                x, y = geo.spot_position(room, window, distance, side)
                height = geo.stand_height(
                    room,
                    plant,
                    current.height_preset,
                    current.height_source,
                    window=window,
                    position=(x, y),
                )
                if height is None:
                    height = current.canopy_height_m
                validate_position(geo.frame_of(room), x, y, height)
                changes.update(x_m=x, y_m=y, canopy_height_m=height)
            else:  # the position stays, the window link goes: the nearest window decides the sill
                position = (
                    None
                    if current.x_m is None or current.y_m is None
                    else (current.x_m, current.y_m)
                )
                height = geo.stand_height(
                    room, plant, current.height_preset, current.height_source, position=position
                )
                if height is not None:
                    changes["canopy_height_m"] = height
            _, resolved = await self._answer_facts(
                tx, actor, plant_id, {LazyFact.spot}, FactState.answered, occurrence_id
            )
            new = await self._add_placement(tx, actor, current, resolved, room=room, **changes)
            return placement_of(new)

    async def set_height(
        self,
        actor: Actor,
        plant_id: PlantId,
        preset: HeightPreset,
        exact_m: float | None = None,
        *,
        canopy_width_m: float | None = None,
        occurrence_id: OccurrenceId | None = None,
    ) -> Placement:
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            await self._require_fact_edit(
                tx, actor, plant, "set_height", facts={LazyFact.height}, occurrence_id=occurrence_id
            )
            current = await self._current(tx.session, plant_id)
            room = await self._room(tx.session, current.room_id)
            position = (
                None if current.x_m is None or current.y_m is None else (current.x_m, current.y_m)
            )
            at_window = next((w for w in room.windows if w.id == current.window_id), None)
            source = HeightSource.entered if preset is HeightPreset.exact else HeightSource.preset
            height = geo.stand_height(
                room, plant, preset, source, window=at_window, position=position
            )
            if height is None:
                height = geo.preset_height(
                    room, preset, exact_m, field="exact_m", window=at_window, position=position
                )
            if canopy_width_m is not None and not (
                canopy_width_m > 0 and math.isfinite(canopy_width_m)
            ):
                raise ValidationFailed("canopy_width_m", "out_of_range")
            # an unknown position still gets the ceiling check: the floor corner stands in for it
            x0, y0 = position or (0.0, 0.0)
            validate_position(geo.frame_of(room), x0, y0, height)
            changes: dict[str, Any] = {
                "canopy_height_m": height,
                "height_preset": preset,
                "height_source": source,
            }
            if canopy_width_m is not None:
                changes["canopy_width_m"] = canopy_width_m
            _, resolved = await self._answer_facts(
                tx, actor, plant_id, {LazyFact.height}, FactState.answered, occurrence_id
            )
            new = await self._add_placement(tx, actor, current, resolved, room=room, **changes)
            return placement_of(new)

    async def place(self, actor: Actor, plant_id: PlantId, placement: PlacementInput) -> Placement:
        require_admin(actor, "place")
        if (placement.x_m is None) != (placement.y_m is None):
            raise ValidationFailed("x_m" if placement.x_m is None else "y_m", "incomplete")
        if placement.canopy_width_m is not None and not (
            placement.canopy_width_m > 0 and math.isfinite(placement.canopy_width_m)
        ):
            raise ValidationFailed("canopy_width_m", "out_of_range")
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            current = await self._current(tx.session, plant_id)
            room = await self._room(tx.session, placement.room_id)
            position = (
                None
                if placement.x_m is None or placement.y_m is None
                else (placement.x_m, placement.y_m)
            )
            preset = placement.height_preset
            if preset is None:  # keep the preset and source (an estimate stays one)
                preset = current.height_preset
                source = current.height_source
            else:
                source = (
                    HeightSource.entered if preset is HeightPreset.exact else HeightSource.preset
                )
            height = geo.stand_height(room, plant, preset, source, position=position)
            if height is None and placement.height_preset is None:
                height = current.canopy_height_m  # nothing to recompute: the height is kept
            elif height is None:
                height = geo.preset_height(
                    room,
                    preset,
                    placement.canopy_height_m,
                    field="canopy_height_m",
                    position=position,
                )
            x0, y0 = position or (0.0, 0.0)  # unknown position: the ceiling is still checked
            validate_position(geo.frame_of(room), x0, y0, height)
            when = placement.effective_from or tx.now
            if when > tx.now + FUTURE_SLACK:
                raise ValidationFailed("effective_from", "future")
            if when < current.effective_from:
                raise ValidationFailed("effective_from", "before_current")
            new = PlantPlacementRow(
                plant_id=plant_id,
                room_id=room.id,
                x_m=placement.x_m,
                y_m=placement.y_m,
                canopy_height_m=height,
                height_preset=preset,
                height_source=source,
                # the width belongs to the plant: carried over when the caller gives none
                canopy_width_m=placement.canopy_width_m
                if placement.canopy_width_m is not None
                else current.canopy_width_m,
                window_id=None,
                spot_distance=None,
                spot_side=None,
                effective_from=when,
                recorded_at=tx.now,
                recorded_by=actor.member_id,
            )
            tx.session.add(new)
            plant.outdoor = room.kind is RoomKind.outdoor
            await tx.session.flush()
            await bump_plant_revision(tx, plant_id)
            await tx.emit(
                ev.PlacementChangedEvent,
                plant_id=plant_id,
                placement_id=new.id,
                room_id=room.id,
                previous_room_id=current.room_id,
                outdoor=room.kind is RoomKind.outdoor,
                effective_from=new.effective_from,
                resolved_occurrence_ids=(),
            )
            return placement_of(new)

    async def placement_at(self, plant_id: PlantId, at: datetime) -> Placement | None:
        async with self._uow.session() as session:
            await self._plant_row(session, plant_id)
            rows = (await self._placement_rows(session, [plant_id])).get(plant_id, [])
        effective = [r for r in rows if r.effective_from <= at]
        return placement_of(effective[-1]) if effective else None

    async def placements(
        self, plant_id: PlantId, *, since: datetime | None = None
    ) -> tuple[Placement, ...]:
        """Oldest first. With `since`: those still in effect at that time or starting after it."""
        async with self._uow.session() as session:
            await self._plant_row(session, plant_id)
            rows = (await self._placement_rows(session, [plant_id])).get(plant_id, [])
        out = [r for i, r in enumerate(rows) if since is None or _ends_after(rows, i, since)]
        return tuple(placement_of(r) for r in out)

    async def room_placements(
        self, room_id: RoomId, *, since: datetime | None = None
    ) -> tuple[Placement, ...]:
        """Every placement in the room of any plant, newest first by effective_from."""
        async with self._uow.session() as session:
            await self._room(session, room_id)
            everyone = await self._placement_rows(session, None)
        out: list[PlantPlacementRow] = []
        for rows in everyone.values():
            for i, row in enumerate(rows):
                if row.room_id == room_id and (
                    since is None or row.effective_from >= since or _ends_after(rows, i, since)
                ):
                    out.append(row)
        out.sort(key=lambda r: (r.effective_from, r.id), reverse=True)
        return tuple(placement_of(r) for r in out)

    async def neighbours(self, plant_id: PlantId, radius_m: float) -> tuple[PlantId, ...]:
        async with self._uow.session() as session:
            await self._plant_row(session, plant_id)
            everyone = await self._placement_rows(session, None)
            active = set(
                (
                    await session.execute(select(PlantRow.id).where(PlantRow.archived_at.is_(None)))
                ).scalars()
            )
        mine = everyone[plant_id][-1]
        if mine.x_m is None or mine.y_m is None:
            return ()
        found = []
        for other_id, rows in everyone.items():
            other = rows[-1]
            if other_id == plant_id or other_id not in active or other.room_id != mine.room_id:
                continue
            if other.x_m is None or other.y_m is None:
                continue
            if math.hypot(other.x_m - mine.x_m, other.y_m - mine.y_m) <= radius_m:
                found.append(PlantId(other_id))
        return tuple(sorted(found))

    async def nearest_windows(self, plant_id: PlantId) -> tuple[WindowDistance, ...]:
        async with self._uow.session() as session:
            await self._plant_row(session, plant_id)
            mine = await self._current(session, plant_id)
            room = await self._room(session, mine.room_id)
        if room.kind is RoomKind.outdoor or mine.x_m is None or mine.y_m is None:
            return ()
        rows = [
            WindowDistance(
                window_id=w.id,
                room_id=room.id,
                distance_m=geo.distance_to_window(room, w, mine.x_m, mine.y_m),
                opens_for_airing=w.opens_for_airing,
            )
            for w in room.windows
        ]
        return tuple(sorted(rows, key=lambda r: (r.distance_m, r.window_id)))

    # -- archive, restore, purge -----------------------------------------------------------------

    async def archive(self, actor: Actor, plant_id: PlantId) -> Plant:
        require_admin(actor, "archive")
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            if plant.archived_at is not None:
                tx.no_event()
                return await self._plant_dto(tx.session, plant)
            plant.archived_at = tx.now
            await tx.session.flush()
            await bump_plant_revision(tx, plant_id)
            cancelled = await self._hooks.run_plant_archived(tx, plant_id)
            await tx.emit(
                ev.PlantArchivedEvent, plant_id=plant_id, cancelled_occurrence_ids=cancelled
            )
            return await self._plant_dto(tx.session, plant)

    async def restore(self, actor: Actor, plant_id: PlantId) -> Plant:
        """Clears archived_at and reopens nothing: the engine creates the occurrences again."""
        require_admin(actor, "restore")
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            if plant.archived_at is None:
                tx.no_event()
                return await self._plant_dto(tx.session, plant)
            plant.archived_at = None
            await tx.session.flush()
            await bump_plant_revision(tx, plant_id)
            await tx.emit(ev.PlantRestoredEvent, plant_id=plant_id)
            return await self._plant_dto(tx.session, plant)

    async def purge(self, actor: Actor, plant_id: PlantId) -> None:
        require_admin(actor, "purge")
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            await self._hooks.run_plant_purged(tx, plant_id)  # T14's rows, before the plant goes
            session = tx.session
            blob_ids = sorted(
                set(
                    (
                        await session.execute(
                            select(PhotoAttachmentRow.blob_id).where(
                                PhotoAttachmentRow.plant_id == plant_id
                            )
                        )
                    ).scalars()
                )
            )
            await session.execute(
                delete(PhotoAttachmentRow).where(PhotoAttachmentRow.plant_id == plant_id)
            )
            gone: set[str] = set()
            for blob_id in blob_ids:  # a blob another plant still uses stays
                released: ReleasedBlob | None = await release_if_unused(
                    tx, self._photos_dir, blob_id
                )
                if released is not None:
                    gone.update(released.hashes)
            await session.execute(delete(PlantFactRow).where(PlantFactRow.plant_id == plant_id))
            await session.execute(
                delete(PlantPlacementRow).where(PlantPlacementRow.plant_id == plant_id)
            )
            await session.execute(
                delete(MessagePlantRow).where(MessagePlantRow.plant_id == plant_id)
            )
            await session.delete(plant)
            await session.flush()
            await tx.emit(ev.PlantPurgedEvent, plant_id=plant_id, blob_hashes=tuple(sorted(gone)))

    # -- lazy facts ------------------------------------------------------------------------------

    async def fact_states(self, plant_id: PlantId) -> Mapping[LazyFact, FactState]:
        async with self._uow.session() as session:
            await self._plant_row(session, plant_id)
            return await self._fact_states(session, plant_id)

    @staticmethod
    async def _fact_states(session: AsyncSession, plant_id: int) -> dict[LazyFact, FactState]:
        stmt = select(PlantFactRow).where(PlantFactRow.plant_id == plant_id)
        return {r.fact: r.state for r in (await session.execute(stmt)).scalars()}

    @staticmethod
    def _first_missing(states: Mapping[LazyFact, FactState]) -> LazyFact | None:
        """The first fact with no row, or one the member skipped (asked rows count as missing)."""
        for fact in LAZY_FACT_ORDER:
            if states.get(fact) in (None, FactState.skipped, FactState.asked):
                return fact
        return None

    async def next_missing_fact(self, plant_id: PlantId) -> LazyFact | None:
        return self._first_missing(await self.fact_states(plant_id))

    async def set_fact_state(
        self,
        actor: Actor,
        plant_id: PlantId,
        fact: LazyFact,
        state: FactState,
        *,
        occurrence_id: OccurrenceId | None = None,
    ) -> None:
        async with self._uow.transaction() as tx:
            plant = await lock_plant(tx, plant_id)
            await self._require_fact_edit(
                tx, actor, plant, "set_fact_state", facts={fact}, occurrence_id=occurrence_id
            )
            state = await self._guarded_state(tx, plant_id, fact, state)
            changed, resolved = await self._answer_facts(
                tx, actor, plant_id, {fact}, state, occurrence_id
            )
            if not (changed or resolved):
                tx.no_event()
                return
            await tx.emit(
                ev.FactStateChangedEvent,
                plant_id=plant_id,
                fact=fact,
                state=state,
                resolved_occurrence_ids=resolved,
            )

    async def missing_fact_count(self) -> int:
        async with self._uow.session() as session:
            ids = (
                (await session.execute(select(PlantRow.id).where(PlantRow.archived_at.is_(None))))
                .scalars()
                .all()
            )
            rows = (await session.execute(select(PlantFactRow))).scalars().all()
        states: dict[int, dict[LazyFact, FactState]] = {}
        for r in rows:
            states.setdefault(r.plant_id, {})[r.fact] = r.state
        return sum(1 for i in ids if self._first_missing(states.get(i, {})) is not None)


def _ends_after(rows: Sequence[PlantPlacementRow], index: int, since: datetime) -> bool:
    """A placement ends when the same plant's next one begins; it is still current at `since`
    when that is later (or there is no next one)."""
    return index + 1 >= len(rows) or rows[index + 1].effective_from > since
