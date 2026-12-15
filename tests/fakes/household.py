"""The canonical sample household (T03): plain data, load_household and seed_cycles.

Every later task and the demo seed reuse it. The data is fixed: no clock, no randomness. A room's
rotation is the compass azimuth of its +y axis; walls are named by outward normal (A = rotation,
B = +90, C = +180, D = +270). load_household works through the service protocols, so it runs
against the fakes and against the real services alike.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from plantnurse.clock import ManualClock
from plantnurse.domain.actor import Actor, member_actor
from plantnurse.domain.ai import SpeciesProfile
from plantnurse.domain.enums import (
    CareKind,
    CheckKind,
    Drainage,
    GlazingPreset,
    GrowingMedium,
    HeightPreset,
    PlantStatus,
    PotSize,
    ProfileSource,
    Railing,
    ReadingLevel,
    RoomKind,
    StatusSource,
    Wall,
    WallReflectance,
    WateringSensitivity,
)
from plantnurse.domain.errors import Refused
from plantnurse.domain.ids import RoomId, SpeciesKey
from plantnurse.domain.light_weather import GeocodeCandidate
from plantnurse.domain.services import (
    CareInput,
    NewPlant,
    ObstructionProfile,
    OutdoorSetup,
    PlacementInput,
    PlantFactsUpdate,
    ReadingInput,
    RoomGeometry,
    ServicesBundle,
    WindowInput,
)
from tests.fakes.engine import GENERIC_PROFILE

LOCATION = GeocodeCandidate(
    city="Berlin",
    region="Berlin",
    country="Germany",
    country_code="DE",
    latitude=52.52,
    longitude=13.41,  # 13.405 rounded to 0.01 as the contract's candidates are
    elevation_m=34.0,
    time_zone="Europe/Berlin",
)
ADMIN_TELEGRAM_ID = 100001
HELPER_TELEGRAM_ID = 100002
MEMBERS = (("alex", "Alex", ADMIN_TELEGRAM_ID), ("anna", "Anna", HELPER_TELEGRAM_ID))
NEW_TO_HOME_ON = date(2026, 11, 28)  # fixed, so the data never depends on the current date


@dataclass(frozen=True)
class WindowData:
    key: str
    wall: Wall
    offset_m: float
    width_m: float
    height_m: float
    sill_m: float
    glazing: GlazingPreset
    opens_for_airing: bool = False
    obstruction_deg: float = 0.0  # a flat horizon mask of this elevation (building opposite)


@dataclass(frozen=True)
class RoomData:
    key: str
    name: str
    kind: RoomKind
    width_m: float
    depth_m: float
    height_m: float
    rotation_deg: float
    reflectance: WallReflectance
    windows: tuple[WindowData, ...] = ()
    outdoor: OutdoorSetup | None = None
    horizon_note: str | None = None  # the data the contract's OutdoorSetup cannot hold


@dataclass(frozen=True)
class PlantData:
    key: str
    nickname: str
    species_key: str | None
    species_name: str | None
    room: str
    medium: GrowingMedium
    sensitivity: WateringSensitivity | None  # None: the unknown class
    status: PlantStatus
    pot_size: PotSize
    drainage: Drainage
    x_m: float
    y_m: float
    preset: HeightPreset
    pot_diameter_cm: float | None = None
    canopy_width_m: float | None = None
    rain_exposed: bool = False
    new_to_home_on: date | None = None
    note: str = ""


@dataclass(frozen=True)
class HouseholdData:
    location: GeocodeCandidate
    members: tuple[tuple[str, str, int], ...]
    rooms: tuple[RoomData, ...]
    plants: tuple[PlantData, ...]


_S = WateringSensitivity
_M = GrowingMedium
_P = PlantStatus

CANONICAL_HOUSEHOLD = HouseholdData(
    location=LOCATION,
    members=MEMBERS,
    rooms=(
        RoomData(
            "living_room",
            "Living room",
            RoomKind.indoor,
            5.0,
            4.0,
            2.6,
            0.0,
            WallReflectance.light,
            windows=(
                WindowData("living_room_south", Wall.C, 1.7, 1.6, 1.5, 0.8, GlazingPreset.double),
                WindowData(
                    "living_room_east",
                    Wall.B,
                    1.5,
                    1.0,
                    1.5,
                    0.8,
                    GlazingPreset.double,
                    opens_for_airing=True,
                ),
            ),
        ),
        RoomData(
            "bedroom",
            "Bedroom",
            RoomKind.indoor,
            3.5,
            3.5,
            2.6,
            0.0,
            WallReflectance.medium,
            windows=(
                WindowData(
                    "bedroom_north",
                    Wall.A,
                    1.15,
                    1.2,
                    1.4,
                    0.9,
                    GlazingPreset.low_e_double,
                    obstruction_deg=20.0,
                ),
            ),
        ),
        RoomData(
            "balcony",
            "Balcony",
            RoomKind.outdoor,
            3.0,
            1.5,
            2.5,
            270.0,
            WallReflectance.medium,
            outdoor=OutdoorSetup(
                slab_above=True, slab_height_m=2.5, railing=Railing.glass, railing_height_m=1.0
            ),
            horizon_note="the building behind it to the east masks the horizon",
        ),
    ),
    plants=(
        PlantData(
            "monstera",
            "Monstera",
            "monstera deliciosa",
            "Monstera deliciosa",
            "living_room",
            _M.soil,
            _S.average,
            _P.healthy,
            PotSize.large,
            Drainage.yes,
            1.0,
            1.0,
            HeightPreset.floor,
        ),
        PlantData(
            "sansevieria",
            "Sansevieria",
            "dracaena trifasciata",
            "Dracaena trifasciata (Sansevieria)",
            "living_room",
            _M.soil,
            _S.drought_tolerant,
            _P.healthy,
            PotSize.medium,
            Drainage.yes,
            4.2,
            1.0,
            HeightPreset.floor,
            note="synonym case",
        ),
        PlantData(
            "orchid",
            "Orchid",
            "phalaenopsis",
            "Phalaenopsis",
            "living_room",
            _M.bark,
            _S.moisture_loving,
            _P.healthy,
            PotSize.small,
            Drainage.yes,
            2.5,
            0.25,
            HeightPreset.sill,
            note="on the south sill",
        ),
        PlantData(
            "pothos_reservoir",
            "Pothos",
            "epipremnum aureum",
            "Epipremnum aureum",
            "living_room",
            _M.clay_pebbles_reservoir,
            _S.average,
            _P.healthy,
            PotSize.medium,
            Drainage.unknown,
            4.5,
            3.0,
            HeightPreset.table,
        ),
        PlantData(
            "calathea",
            "Calathea",
            "goeppertia",
            "Goeppertia (Calathea)",
            "living_room",
            _M.soil,
            _S.moisture_loving,
            _P.critical,
            PotSize.medium,
            Drainage.no,
            1.2,
            3.2,
            HeightPreset.table,
            note="pot with no drainage hole",
        ),
        PlantData(
            "fern",
            "Fern",
            "nephrolepis exaltata",
            "Nephrolepis exaltata",
            "bedroom",
            _M.soil,
            _S.moisture_loving,
            _P.stressed,
            PotSize.medium,
            Drainage.yes,
            1.0,
            3.0,
            HeightPreset.shelf,
            note="shelf at 1.2 m",
        ),
        PlantData(
            "aloe",
            "Aloe",
            "aloe vera",
            "Aloe vera",
            "bedroom",
            _M.soil,
            _S.drought_tolerant,
            _P.healthy,
            PotSize.extra_large,
            Drainage.yes,
            2.8,
            2.5,
            HeightPreset.floor,
            pot_diameter_cm=30.0,
            canopy_width_m=0.12,
            note="pot far too large",
        ),
        PlantData(
            "tradescantia_water",
            "Tradescantia",
            "tradescantia zebrina",
            "Tradescantia zebrina",
            "bedroom",
            _M.water_culture,
            _S.average,
            _P.healthy,
            PotSize.small,
            Drainage.unknown,
            3.0,
            1.0,
            HeightPreset.table,
        ),
        PlantData(
            "unknown_plant",
            "Plant 9",
            None,
            None,
            "bedroom",
            _M.unknown,
            None,
            _P.healthy,
            PotSize.unknown,
            Drainage.unknown,
            1.8,
            1.8,
            HeightPreset.table,
            new_to_home_on=NEW_TO_HOME_ON,
            note="species, medium and last watering unknown",
        ),
        PlantData(
            "basil",
            "Basil",
            "ocimum basilicum",
            "Ocimum basilicum",
            "balcony",
            _M.soil,
            _S.moisture_loving,
            _P.healthy,
            PotSize.small,
            Drainage.yes,
            0.5,
            0.5,
            HeightPreset.floor,
            rain_exposed=True,
        ),
        PlantData(
            "rosemary",
            "Rosemary",
            "salvia rosmarinus",
            "Salvia rosmarinus",
            "balcony",
            _M.soil,
            _S.drought_tolerant,
            _P.healthy,
            PotSize.medium,
            Drainage.yes,
            1.5,
            0.5,
            HeightPreset.floor,
            rain_exposed=True,
        ),
        PlantData(
            "pelargonium",
            "Pelargonium",
            "pelargonium",
            "Pelargonium",
            "balcony",
            _M.soil,
            _S.average,
            _P.stressed,
            PotSize.medium,
            Drainage.yes,
            2.4,
            0.5,
            HeightPreset.floor,
            note="under the slab, not rain-exposed",
        ),
    ),
)


def _profile(p: PlantData) -> SpeciesProfile:
    assert p.species_key is not None
    # a plant with no class keeps the generic source: both engines read it as the unknown class
    source = ProfileSource.seed if p.sensitivity is not None else ProfileSource.generic
    return GENERIC_PROFILE.model_copy(
        update={
            "species_key": SpeciesKey(p.species_key),
            "scientific_name": p.species_name,
            "watering_sensitivity": p.sensitivity or WateringSensitivity.average,
            "source": source,
        }
    )


CANONICAL_PROFILES: Mapping[SpeciesKey, SpeciesProfile] = {
    SpeciesKey(p.species_key): _profile(p)
    for p in CANONICAL_HOUSEHOLD.plants
    if p.species_key is not None
}


class SpeciesPut(Protocol):
    """What load_household needs of a species store (T04's FakeSpeciesKnowledge is not imported)."""

    def put(self, profile: SpeciesProfile) -> None: ...


HouseholdIds = Mapping[str, int]  # stable key ("monstera", "living_room", "alex") to ID


def _geometry(r: RoomData) -> RoomGeometry:
    windows = tuple(
        WindowInput(
            wall=w.wall,
            offset_m=w.offset_m,
            width_m=w.width_m,
            height_m=w.height_m,
            sill_m=w.sill_m,
            reveal_depth_m=0.2,
            glazing=w.glazing,
            glazed_fraction=0.75,
            opens_for_airing=w.opens_for_airing,
            obstruction=ObstructionProfile(elevations_deg=(w.obstruction_deg,) * 24),
        )
        for w in r.windows
    )
    return RoomGeometry(
        name=r.name,
        kind=r.kind,
        width_m=r.width_m,
        depth_m=r.depth_m,
        height_m=r.height_m,
        rotation_deg=r.rotation_deg,
        wall_reflectance=r.reflectance,
        outdoor=r.outdoor,
        windows=windows,
    )


async def load_household(
    services: ServicesBundle,
    actor: Actor,
    *,
    species: SpeciesPut | None = None,
    only: Collection[str] | None = None,
) -> HouseholdIds:
    """Create the canonical household through the service protocols; return each created ID by key.

    actor must be the admin. With species, every canonical profile is put there first (the class of
    a plant comes from its profile). With only, the members, location and rooms are created and only
    the plants whose keys are listed. A second call on the same services raises
    Refused("household_loaded")."""
    if await services.inventory.rooms():
        raise Refused("household_loaded")
    ids: dict[str, int] = {}
    if species is not None:
        for profile in CANONICAL_PROFILES.values():
            species.put(profile)
    for key, name, telegram_id in MEMBERS:
        if telegram_id == ADMIN_TELEGRAM_ID:
            member = await services.users.ensure_admin(telegram_id)
            await services.users.touch_profile(telegram_id, name)
        else:
            invite = await services.users.create_invite(actor)
            member = await services.users.redeem_invite(invite.code, telegram_id, name)
        ids[key] = member.id
    await services.household.set_location(actor, LOCATION)
    for r in CANONICAL_HOUSEHOLD.rooms:
        room = await services.inventory.create_room(actor, _geometry(r))
        ids[r.key] = room.id
        for data, window in zip(r.windows, room.windows, strict=True):
            ids[data.key] = window.id
    for p in CANONICAL_HOUSEHOLD.plants:
        if only is not None and p.key not in only:
            continue
        plant = await services.inventory.create_plant(
            actor,
            NewPlant(
                room_id=RoomId(ids[p.room]),
                nickname=p.nickname,
                species_key=SpeciesKey(p.species_key) if p.species_key else None,
                species_name=p.species_name,
                medium=p.medium,
                pot_size=p.pot_size,
                drainage=p.drainage,
                rain_exposed=p.rain_exposed,
                new_to_home_on=p.new_to_home_on,
            ),
        )
        ids[p.key] = plant.id
        if p.pot_diameter_cm is not None:
            await services.inventory.update_facts(
                actor, plant.id, PlantFactsUpdate(pot_diameter_cm=p.pot_diameter_cm)
            )
        await services.inventory.place(
            actor,
            plant.id,
            PlacementInput(
                room_id=RoomId(ids[p.room]),
                x_m=p.x_m,
                y_m=p.y_m,
                height_preset=p.preset,
                canopy_width_m=p.canopy_width_m,
            ),
        )
        if p.status is not PlantStatus.healthy:
            await services.health.set_status(
                actor, plant.id, p.status, reason="canonical household", source=StatusSource.admin
            )
    return ids


_READY_LEVEL: dict[CheckKind, ReadingLevel] = {
    CheckKind.top_2cm: ReadingLevel.dry,
    CheckKind.finger_depth: ReadingLevel.dry,
    CheckKind.whole_pot: ReadingLevel.dry_through,
    CheckKind.bark_weight: ReadingLevel.light_silvery,
    CheckKind.reservoir: ReadingLevel.empty,
}


async def seed_cycles(
    services: ServicesBundle,
    plant_key: str,
    n: int,
    interval_days: int,
    end: datetime,
    *,
    actor: Actor | None = None,
    clock: ManualClock | None = None,
) -> None:
    """Add n completed watering cycles to a canonical plant, the last watering at end.

    That is n + 1 waterings, interval_days apart, each cycle ending with a ready reading (taken 1
    hour before the next watering) and the watering itself, so a plant with n >= 3 is past
    calibration. With a clock, each entry is recorded at its own time (the clock goes there and is
    put back), so every reading is recorded after the watering that opened its cycle; without one
    everything is recorded now. The plant must be a soil, bark or reservoir plant."""
    data = next(p for p in CANONICAL_HOUSEHOLD.plants if p.key == plant_key)
    plant = next(p for p in await services.inventory.plants() if p.nickname == data.nickname)
    if actor is None:
        admin = await services.users.admin()
        actor = member_actor(admin.id, admin.role)
    kind = {
        GrowingMedium.clay_pebbles_reservoir: CareKind.refill,
        GrowingMedium.water_culture: CareKind.water_change,
    }.get(plant.medium, CareKind.water)
    check = _check_kind(plant.medium, data.sensitivity)
    original = clock.now() if clock is not None else None
    waterings = [end - timedelta(days=interval_days * (n - i)) for i in range(n + 1)]
    try:
        for i, at in enumerate(waterings):
            if i > 0 and check is not None:
                seen = at - timedelta(hours=1)
                if clock is not None:
                    clock.set(seen + timedelta(minutes=1))
                await services.care.record_reading(
                    actor,
                    plant.id,
                    ReadingInput(check_kind=check, level=_READY_LEVEL[check], happened_at=seen),
                )
            if clock is not None:
                clock.set(at + timedelta(minutes=1))
            await services.care.log_care(actor, plant.id, CareInput(kind=kind, happened_at=at))
    finally:
        if clock is not None and original is not None:
            clock.set(original)


def _check_kind(medium: GrowingMedium, sensitivity: WateringSensitivity | None) -> CheckKind | None:
    if medium is GrowingMedium.water_culture:
        return None
    if medium is GrowingMedium.bark:
        return CheckKind.bark_weight
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return CheckKind.reservoir
    if sensitivity is WateringSensitivity.moisture_loving:
        return CheckKind.top_2cm
    if sensitivity is WateringSensitivity.drought_tolerant:
        return CheckKind.whole_pot
    return CheckKind.finger_depth
