"""The resolver: builds each renderer's input DTO from IDs through other packages' protocols
(render.md rule 14: read-only calls only, never a table, an AI route or a generation method).

It also returns the bytes (or file) of every image the DTO names by hash, so drawing needs no more calls.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from plantnurse.clock import Clock, local_date, local_to_utc
from plantnurse.domain.ai import SpeciesKnowledge, SpeciesProfile
from plantnurse.domain.art import BACKDROP_COUNT, ArtLibrary, asset_kind
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CareOrigin,
    HealthLogKind,
    PhotoSize,
    ViewType,
)
from plantnurse.domain.errors import NotAvailable, NotFound, ValidationFailed
from plantnurse.domain.ids import AssetKey, AttachmentId, PlantId, RoomId
from plantnurse.domain.light_weather import Light
from plantnurse.domain.render import (
    ArtRef,
    CardImage,
    CareTick,
    ChartMonth,
    HealthTimelineInput,
    LastWatering,
    LightSummary,
    MapPlant,
    MapWindow,
    NextAction,
    PhotoRef,
    PlaceholderRef,
    PlantCardInput,
    RoomMapInput,
    SpeciesLabel,
    StatusMark,
    SunChartInput,
    SunPoint,
    TimelinePhoto,
)
from plantnurse.domain.services import (
    Attachment,
    Care,
    Health,
    Household,
    Inventory,
    Photos,
    Plant,
    Users,
)
from plantnurse.render.constants import (
    CARD_PHOTO_LOOKBACK,
    PLACEHOLDER_NAME,
    TIMELINE_DAYS_MAX,
    TIMELINE_DAYS_MIN,
    TIMELINE_FETCH_LIMIT,
    TIMELINE_MAX_PHOTOS,
)
from plantnurse.render.raster import Sources


@dataclass(frozen=True)
class Ports:
    """The protocols Render may consume, each behind a getter so the container can fill them late."""

    household: Callable[[], Household]
    users: Callable[[], Users]
    inventory: Callable[[], Inventory]
    photos: Callable[[], Photos]
    care: Callable[[], Care]
    health: Callable[[], Health]
    engine: Callable[[], Engine]
    light: Callable[[], Light]
    species: Callable[[], SpeciesKnowledge]
    advisor: Callable[[], CareAdvisor]
    art: Callable[[], ArtLibrary | None]


@dataclass
class Resolved:
    data: BaseModel
    plant_id: PlantId | None
    attachments: tuple[AttachmentId, ...] = ()
    sources: Sources = field(default_factory=dict)


class Resolver:
    def __init__(self, clock: Clock, ports: Ports) -> None:
        self._clock = clock
        self._p = ports

    async def _zone(self) -> ZoneInfo:
        return ZoneInfo(await self._p.household().time_zone())

    async def _profile(self, plant: Plant) -> SpeciesProfile | None:
        if plant.species_key is None:
            return None
        return await self._p.species().get(plant.species_key)

    async def _light(self, plant: Plant, profile: SpeciesProfile | None) -> LightSummary:
        if profile is None:
            return LightSummary(band=None, no_species=True)
        try:
            verdict = await self._p.light().light_verdict(
                plant.id, profile.light_class, profile.sun_tolerance
            )
        except NotAvailable as unavailable:
            return LightSummary(band=None, unavailable=unavailable.reason)
        return LightSummary(band=verdict.band, scorch=verdict.scorch_risk)

    # -- plant card -------------------------------------------------------------------------

    async def plant_card(self, plant_id: PlantId) -> Resolved:
        p = self._p
        plant = await p.inventory().plant(plant_id)
        profile = await self._profile(plant)
        archived = plant.archived_at is not None
        sources: dict[str, bytes | Path] = {}
        attachments: list[AttachmentId] = []

        if plant.species_key is None:
            species = SpeciesLabel(name=None, state="not_identified")
        else:
            name = plant.species_name or (profile.common_name if profile else None)
            state = "confirmed" if plant.species_confirmed else "estimate"
            species = SpeciesLabel(name=name or str(plant.species_key), state=state)

        room_name = None
        if plant.placement is not None:
            room_name = (await p.inventory().room(plant.placement.room_id)).name

        risks = tuple(
            r.kind
            for r in sorted(
                await p.advisor().standing_risks(plant_id), key=lambda r: (r.opened_at, r.risk_id)
            )
            if r.closed_at is None
        )

        next_action = None
        if not archived:
            try:
                advice = await p.engine().guarded_advice(plant_id)
                next_action = NextAction(
                    action=advice.action, amount_ml=advice.amount_ml, medium=plant.medium
                )
            except (NotFound, NotAvailable):
                next_action = None

        last = await self._last_watering(plant_id)
        image = await self._card_image(plant, sources, attachments)
        backdrop = await self._backdrop(plant_id, sources)
        data = PlantCardInput(
            plant_id=plant_id,
            nickname=plant.nickname,
            species=species,
            status=plant.status,
            archived=archived,
            room_name=room_name,
            light=await self._light(plant, profile),
            risks=risks,
            next_action=next_action,
            last_watering=last,
            image=image,
            backdrop=backdrop,
        )
        return Resolved(data, plant_id, tuple(attachments), sources)

    async def _last_watering(self, plant_id: PlantId) -> LastWatering | None:
        entry = await self._p.care().last_watering(plant_id, include_intake=True)
        if entry is None:
            return None
        zone = await self._zone()
        reported = entry.origin is CareOrigin.intake
        name = None
        if not reported:
            try:
                name = (await self._p.users().member(entry.member_id)).display_name
            except NotFound:
                name = None
        return LastWatering(
            on=local_date(entry.happened_at, zone), member_name=name, reported=reported
        )

    async def _card_image(
        self, plant: Plant, sources: dict[str, bytes | Path], attachments: list[AttachmentId]
    ) -> CardImage:
        photos = await self._p.photos().attachments(plant.id, limit=CARD_PHOTO_LOOKBACK)
        newest = sorted(photos, key=lambda a: (a.attached_at, a.id), reverse=True)
        chosen = next((a for a in newest if a.view_type is ViewType.whole_plant), None)
        chosen = chosen or (newest[0] if newest else None)
        if chosen is not None:
            try:
                stored = await self._p.photos().stored(chosen.id, PhotoSize.px1568)
            except NotFound:
                stored = None
            if stored is not None:
                sources[stored.sha256] = stored.data
                attachments.append(chosen.id)
                return PhotoRef(
                    attachment_id=chosen.id, size=PhotoSize.px1568, sha256=stored.sha256
                )
        art = self._p.art()
        if art is not None and plant.species_key is not None:
            key = AssetKey(f"species:{plant.species_key}")
            try:
                asset_kind(key)
                found = await art.get(key)
            except ValidationFailed:
                found = None
            if found is not None:
                sources[found.sha256] = found.path
                return ArtRef(asset_id=found.asset_id, key=found.key, sha256=found.sha256)
        return PlaceholderRef(name=PLACEHOLDER_NAME)

    async def _backdrop(self, plant_id: PlantId, sources: dict[str, bytes | Path]) -> ArtRef | None:
        art = self._p.art()
        if art is None:
            return None
        found = []
        for n in range(1, BACKDROP_COUNT + 1):
            image = await art.get(AssetKey(f"backdrop:{n}"))
            if image is not None:
                found.append(image)
        if not found:
            return None
        pick = found[plant_id % len(found)]
        sources[pick.sha256] = pick.path
        return ArtRef(asset_id=pick.asset_id, key=pick.key, sha256=pick.sha256)

    # -- room map ---------------------------------------------------------------------------

    async def room_map(self, room_id: RoomId) -> Resolved:
        p = self._p
        room = await p.inventory().room(room_id)
        zone = await self._zone()
        today = local_date(self._clock.now(), zone)
        plants: list[MapPlant] = []
        for plant in sorted(await p.inventory().plants(room_id=room_id), key=lambda x: x.id):
            if plant.archived_at is not None:
                continue
            light = await self._light(plant, await self._profile(plant))
            spot = plant.placement
            plants.append(
                MapPlant(
                    plant_id=plant.id,
                    nickname=plant.nickname,
                    x_m=spot.x_m if spot else None,
                    y_m=spot.y_m if spot else None,
                    band=light.band,
                    scorch=light.scorch,
                )
            )
        sun: tuple[SunPoint, ...] = ()
        unavailable = None
        try:
            path = await p.light().sun_path(today)
            sun = tuple(
                SunPoint(azimuth_deg=s.azimuth_deg, elevation_deg=s.elevation_deg)
                for s in path.samples
                if s.elevation_deg > 0
            )
        except NotAvailable as e:
            unavailable = e.reason
        data = RoomMapInput(
            room_id=room_id,
            name=room.name,
            kind=room.kind,
            width_m=room.width_m,
            depth_m=room.depth_m,
            rotation_deg=room.rotation_deg,
            windows=tuple(
                MapWindow(window_id=w.id, wall=w.wall, offset_m=w.offset_m, width_m=w.width_m)
                for w in sorted(room.windows, key=lambda w: w.id)
            ),
            plants=tuple(plants),
            local_date=today,
            sun_path=sun,
            sun_path_unavailable=unavailable,
        )
        return Resolved(data, None)

    # -- sun chart --------------------------------------------------------------------------

    async def sun_chart(self, plant_id: PlantId) -> Resolved:
        p = self._p
        plant = await p.inventory().plant(plant_id)
        profile = await self._profile(plant)
        zone = await self._zone()
        month = self._clock.now().astimezone(zone).month
        spot = plant.placement
        base = {
            "plant_id": plant_id,
            "nickname": plant.nickname,
            "current_month": month,
            "canopy_height_m": spot.canopy_height_m if spot else 0.0,
            "height_source": spot.height_source if spot else "default",
            "profile_reviewed": profile.reviewed if profile else None,
        }
        survival = good = None
        if profile is not None:
            limits = p.light().thresholds(profile.light_class)
            survival, good = limits.survival_min, limits.good_growth_min
        light_class = profile.light_class if profile else None
        try:
            mp = await p.light().monthly_profile(plant_id)
        except NotAvailable as e:
            return Resolved(
                SunChartInput(
                    **base,
                    unavailable=e.reason,
                    months=(),
                    light_class=light_class,
                    survival=survival,
                    good_growth=good,
                    growing_season_months=(),
                ),
                plant_id,
            )
        base["height_source"] = mp.height_source
        data = SunChartInput(
            **base,
            months=tuple(
                ChartMonth(
                    month=m.month,
                    dli_level=m.dli_level,
                    dli_tilted=m.dli_tilted,
                    sun_hours=m.sun_hours,
                )
                for m in mp.months
            ),
            light_class=light_class,
            survival=survival,
            good_growth=good,
            growing_season_months=tuple(sorted(mp.brightest_months)),
        )
        return Resolved(data, plant_id)

    # -- health timeline --------------------------------------------------------------------

    async def health_timeline(self, plant_id: PlantId, days: int) -> Resolved:
        if not TIMELINE_DAYS_MIN <= days <= TIMELINE_DAYS_MAX:
            raise ValidationFailed("days", "out_of_range")
        p = self._p
        plant = await p.inventory().plant(plant_id)
        zone = await self._zone()
        end_on = local_date(self._clock.now(), zone)
        start_on = end_on - timedelta(days=days - 1)
        since = local_to_utc(start_on, time(0, 0), zone)

        history = [
            e
            for e in await p.health().status_history(plant_id, since=since)
            if e.kind is HealthLogKind.status_change and e.new_status is not None
        ]
        history.sort(key=lambda e: (e.happened_at, e.id))
        initial = (history[0].old_status or history[0].new_status) if history else plant.status
        assert initial is not None
        changes = tuple(
            StatusMark(on=local_date(e.happened_at, zone), status=e.new_status)
            for e in history
            if e.new_status is not None
        )

        ticks = sorted(
            (
                CareTick(on=local_date(e.happened_at, zone), kind=e.kind)
                for e in await p.care().entries(plant_id, since=since)
                if e.origin is not CareOrigin.intake and e.voided_at is None
            ),
            key=lambda t: (t.on, t.kind.value),
        )
        ticks = [t for t in ticks if start_on <= t.on <= end_on]

        sources: dict[str, bytes | Path] = {}
        in_window: list[Attachment] = [
            a
            for a in await p.photos().attachments(plant_id, limit=TIMELINE_FETCH_LIMIT)
            if start_on <= local_date(a.attached_at, zone) <= end_on
        ]
        in_window.sort(key=lambda a: (a.attached_at, a.id), reverse=True)
        photos: list[TimelinePhoto] = []
        for a in in_window:
            if len(photos) == TIMELINE_MAX_PHOTOS:
                break
            try:
                stored = await p.photos().stored(a.id, PhotoSize.thumbnail)
            except NotFound:
                continue
            sources[stored.sha256] = stored.data
            ref = PhotoRef(attachment_id=a.id, size=PhotoSize.thumbnail, sha256=stored.sha256)
            photos.append(TimelinePhoto(on=local_date(a.attached_at, zone), photo=ref))
        photos.sort(key=lambda t: (t.on, t.photo.attachment_id))
        data = HealthTimelineInput(
            plant_id=plant_id,
            nickname=plant.nickname,
            start_on=start_on,
            end_on=end_on,
            initial_status=initial,
            status_changes=changes,
            photos=tuple(photos),
            care_ticks=tuple(ticks),
        )
        return Resolved(data, plant_id, tuple(t.photo.attachment_id for t in photos), sources)
