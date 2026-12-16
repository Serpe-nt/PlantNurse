"""FakeRender: the Render protocol of render.md without fonts or layout.

It keeps the real contract: a cache key from `content_hash` over kind, renderer version, theme version,
libraries and the input it was given, files under `<data_dir>/render/<key[:2]>/<key>.png` at the
`RENDER_SIZES` of each kind, byte-identical redraws after the file is deleted, and file IDs kept on the
cache row. The picture itself is a few flat blocks coloured from the key (deterministic PNG, no metadata).

Arrange (`FakeRenderArrange`): `plant(nickname, with_photo=False)`, `rename(plant_id, nickname)`,
`room(rotation_deg=0.0, windows=())`, `clear_location()`, `sample()`. Controls: `on_photo_deleted`,
`on_plant_purged` (render.md rule 12), `calls` (method names, in order), `cache_keys()`.
Nothing here reads the system clock; "today" is the injected clock in the household zone.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from plantnurse.clock import Clock
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import Language, RenderKind
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId, RoomId
from plantnurse.domain.render import RENDER_SIZES, Render, RenderResult

RENDERER_VERSION = "fake-1"  # bump when the fake's drawing changes
THEME_VERSION = "fake-theme-1"
HOUSEHOLD_ZONE = "Europe/Berlin"


@dataclass(frozen=True)
class Sample:
    plant_id: PlantId
    room_id: RoomId


@dataclass
class _Plant:
    nickname: str
    photo: AttachmentId | None


@dataclass
class _Row:
    kind: RenderKind
    path: Path
    plant_id: PlantId | None
    attachment_ids: tuple[AttachmentId, ...]
    telegram_file_id: str | None = None


def _png(kind: RenderKind, key: str) -> bytes:
    """Deterministic PNG: flat blocks coloured from the key; fixed zlib level, no metadata chunks."""
    width, height = RENDER_SIZES[kind]
    raw = bytes.fromhex(key)
    image = Image.new("RGB", (width, height), (raw[0], raw[1], raw[2]))
    draw = ImageDraw.Draw(image)
    for i in range(4):
        x0 = (raw[3 + i] * width) // 512
        y0 = (raw[8 + i] * height) // 512
        draw.rectangle(
            (x0, y0, x0 + width // 4, y0 + height // 4),
            fill=(raw[12 + i], raw[16 + i], raw[20 + i]),
        )
    out = io.BytesIO()
    image.save(out, format="PNG", compress_level=6)
    return out.getvalue()


class FakeRenderArrange:
    def __init__(self, fake: FakeRender) -> None:
        self._f = fake

    async def plant(self, nickname: str, with_photo: bool = False) -> PlantId:
        f = self._f
        f._next_plant += 1
        pid = PlantId(f._next_plant)
        photo = None
        if with_photo:
            f._next_attachment += 1
            photo = AttachmentId(f._next_attachment)
        f._plants[pid] = _Plant(nickname, photo)
        return pid

    async def rename(self, plant_id: PlantId, nickname: str) -> None:
        self._f._plant(plant_id).nickname = nickname

    async def room(
        self, rotation_deg: float = 0.0, windows: tuple[tuple[str, float, float], ...] = ()
    ) -> RoomId:
        f = self._f
        f._next_room += 1
        rid = RoomId(f._next_room)
        f._rooms[rid] = {"rotation_deg": rotation_deg, "windows": [list(w) for w in windows]}
        return rid

    async def clear_location(self) -> None:
        self._f._location = False

    async def sample(self) -> Sample:
        return Sample(
            plant_id=await self.plant("Fern", with_photo=True),
            room_id=await self.room(30.0, (("C", 1.0, 1.2),)),
        )


class FakeRender:
    def __init__(self, clock: Clock, data_dir: Path) -> None:
        self._clock = clock
        self._dir = data_dir
        self._plants: dict[PlantId, _Plant] = {}
        self._rooms: dict[RoomId, dict[str, object]] = {}
        self._rows: dict[str, _Row] = {}
        self._location = True
        self._next_plant = 0
        self._next_room = 0
        self._next_attachment = 0
        self.calls: list[str] = []
        self.arrange = FakeRenderArrange(self)

    def _plant(self, plant_id: PlantId) -> _Plant:
        rec = self._plants.get(plant_id)
        if rec is None:
            raise NotFound("plant", plant_id)
        return rec

    def cache_keys(self) -> tuple[str, ...]:
        return tuple(sorted(self._rows))

    async def _result(
        self,
        kind: RenderKind,
        data: dict[str, object],
        plant_id: PlantId | None,
        attachments: tuple[AttachmentId, ...],
        lang: Language = Language.en,
    ) -> RenderResult:
        if lang is not Language.en:  # English keys stay as they were (i18n.md section 4)
            data = {**data, "language": lang}
        key = content_hash(
            {
                "kind": kind,
                "renderer_version": RENDERER_VERSION,
                "theme_version": THEME_VERSION,
                "libraries": {},
                "input": data,
            }
        )
        row = self._rows.get(key)
        if row is None:
            path = (self._dir / "render" / key[:2] / f"{key}.png").resolve()
            row = self._rows[key] = _Row(kind, path, plant_id, attachments)
        if not row.path.exists():
            row.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = row.path.with_suffix(".tmp")
            tmp.write_bytes(_png(kind, key))
            tmp.replace(row.path)
        width, height = RENDER_SIZES[kind]
        return RenderResult(
            key=key,
            kind=kind,
            path=row.path,
            width=width,
            height=height,
            telegram_file_id=row.telegram_file_id,
        )

    async def plant_card(self, plant_id: PlantId, *, lang: Language = Language.en) -> RenderResult:
        self.calls.append("plant_card")
        p = self._plant(plant_id)
        return await self._result(
            RenderKind.plant_card,
            {
                "plant_id": plant_id,
                "nickname": p.nickname,
                "photo": p.photo,
                "location": self._location,
            },
            plant_id,
            (p.photo,) if p.photo is not None else (),
            lang,
        )

    async def room_map(self, room_id: RoomId, *, lang: Language = Language.en) -> RenderResult:
        self.calls.append("room_map")
        room = self._rooms.get(room_id)
        if room is None:
            raise NotFound("room", room_id)
        return await self._result(
            RenderKind.room_map,
            {"room_id": room_id, "room": room, "sun_path": self._location},
            None,
            (),
            lang,
        )

    async def sun_chart(self, plant_id: PlantId, *, lang: Language = Language.en) -> RenderResult:
        self.calls.append("sun_chart")
        p = self._plant(plant_id)
        return await self._result(
            RenderKind.sun_chart,
            {
                "plant_id": plant_id,
                "nickname": p.nickname,
                "unavailable": None if self._location else "no_location",
            },
            plant_id,
            (),
            lang,
        )

    async def health_timeline(
        self, plant_id: PlantId, days: int = 90, *, lang: Language = Language.en
    ) -> RenderResult:
        self.calls.append("health_timeline")
        p = self._plant(plant_id)
        if not 1 <= days <= 365:
            raise ValidationFailed("days", "out_of_range")
        today = self._clock.now().astimezone(ZoneInfo(HOUSEHOLD_ZONE)).date().isoformat()
        return await self._result(
            RenderKind.health_timeline,
            {"plant_id": plant_id, "nickname": p.nickname, "days": days, "end_on": today},
            plant_id,
            (p.photo,) if p.photo is not None else (),
            lang,
        )

    async def set_file_id(self, key: str, file_id: str) -> None:
        row = self._rows.get(key)
        if row is not None:
            row.telegram_file_id = file_id

    async def forget_file_id(self, key: str) -> None:
        row = self._rows.get(key)
        if row is not None:
            row.telegram_file_id = None

    def _drop(self, keys: list[str]) -> None:
        for k in keys:
            row = self._rows.pop(k)
            row.path.unlink(missing_ok=True)

    async def on_photo_deleted(self, attachment_id: AttachmentId) -> None:
        self._drop([k for k, r in self._rows.items() if attachment_id in r.attachment_ids])

    async def on_plant_purged(self, plant_id: PlantId) -> None:
        self._plants.pop(plant_id, None)
        self._drop(
            [
                k
                for k, r in self._rows.items()
                if r.plant_id == plant_id or r.kind is RenderKind.room_map
            ]
        )


def _check(fake: FakeRender) -> Render:
    return fake
