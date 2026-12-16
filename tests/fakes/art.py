"""FakeArtLibrary: the ArtLibrary protocol of art.md with a scripted provider and real image files.

Images are real PNGs written under `<data_dir>/art/<sha256[:2]>/<sha256>.png`, content-addressed, at the
`ART_SIZES` of the kind. The output check of art.md rule 11 is real (decodes, size, luminance deviation).
Like the real library, the fake's checks cannot see lettering or watermarks; approval is the gate.

Arrange (`FakeArtArrange`): `actor(name)` for admin, helper, system; `art_on(on)`, `meta_key(on)`, `cap(n)`,
`running(on)` (another generation call is "still running"), `script_provider(*results)` with results
"good", "empty", "wrong_size", "uniform", "error", "small", "large" (consumed one per provider call, then "good"
for ever). "wrong_size" is twice as wide as the kind (a wrong aspect ratio for every kind); "small" has the right
ratio at half the size (too small); "large" has the right ratio within 1 % at a little over twice the size, with
the same bytes for every call of a kind, and is stored resized to a PNG at `ART_SIZES`. Results at the size of the
kind are stored as the provider's bytes,
`provider_calls()`, `add_plant(species_key)`, `archive_plant(plant_id)`, `bump_style()`,
`delete_file(asset_id)`, `events(event_type)`, `art_dir()`.
Defaults: art on, key configured, cap 500. Nothing reads the system clock.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageStat, UnidentifiedImageError

from plantnurse.clock import Clock
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.art import (
    APPROVAL_NOTE,
    ART_IMAGE_COST_USD,
    ART_SIZES,
    AVATAR_CANDIDATES,
    BACKDROP_COUNT,
    DISCLOSURE_TEXT,
    SPLASH_CANDIDATES,
    UI_ASSETS,
    ArtAsset,
    ArtFileProblem,
    ArtImage,
    ArtLibrary,
    ArtStoreReport,
    ArtUsage,
    GenerationReport,
    PendingArt,
    asset_kind,
)
from plantnurse.domain.enums import ActorKind, ArtKind, ArtState, Language, Role
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused
from plantnurse.domain.ids import ArtAssetId, AssetKey, MemberId, PlantId

PROVIDER_FAILURE_STOP = 3  # consecutive failed keys before a run stops (art.md rule 7)
DEFAULT_CAP = 500  # DEFAULTS.art_image_cap
MIN_LUMINANCE_STDEV = 4.0  # art.md rule 11
ADMIN = member_actor(MemberId(1), Role.admin)
HELPER = member_actor(MemberId(2), Role.helper)

ProviderResult = Literal["good", "empty", "wrong_size", "uniform", "error", "small", "large"]
ASPECT_TOLERANCE = 0.01  # art.md rule 11


class _ProviderError(Exception):
    pass


@dataclass
class _Row:
    asset: ArtAsset
    path: Path | None


@dataclass
class _Plant:
    species_key: str | None
    archived: bool = False


@dataclass
class _Provider:
    queue: list[ProviderResult] = field(default_factory=list)
    calls: int = 0

    def generate(self, key: str, version: int, kind: ArtKind) -> bytes:
        self.calls += 1
        result: ProviderResult = self.queue.pop(0) if self.queue else "good"
        width, height = ART_SIZES[kind]
        if result == "error":
            raise _ProviderError(key)
        if result == "empty":
            return b""
        if result == "wrong_size":
            width *= 2  # a wrong ratio, not merely another size
        elif result == "small":
            width, height = width // 2, height // 2
        elif result == "large":
            width, height = width * 2 + 4, height * 2
        tag = f"large|{kind}" if result == "large" else f"{key}|{version}|{self.calls}"
        seed = hashlib.sha256(tag.encode()).digest()
        image = Image.new("RGB", (width, height), (seed[0], seed[1], seed[2]))
        if result != "uniform":
            draw = ImageDraw.Draw(image)
            for i in range(4):
                x0, y0 = (seed[3 + i] * width) // 300, (seed[8 + i] * height) // 300
                draw.rectangle(
                    (x0, y0, x0 + width // 3, y0 + height // 3),
                    fill=(255 - seed[12 + i], seed[16 + i], 255 - seed[20 + i]),
                )
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()


def _check_output(data: bytes, kind: ArtKind) -> bool:
    """art.md rule 11: decodes, ratio within 1 % and not smaller than the kind's size, not nearly uniform."""
    if not data:
        return False
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError):
        return False
    (width, height), (ew, eh) = image.size, ART_SIZES[kind]
    if width < ew or height < eh or abs(width * eh - height * ew) > ASPECT_TOLERANCE * height * ew:
        return False
    return float(ImageStat.Stat(image.convert("L")).stddev[0]) >= MIN_LUMINANCE_STDEV


def _fit(data: bytes, size: tuple[int, int]) -> bytes:
    """art.md rule 12: bytes at the kind's size stay; others are centre-cropped to the ratio, resized, PNG."""
    image = Image.open(io.BytesIO(data))
    if image.size == size:
        return data
    (width, height), (ew, eh) = image.size, size
    crop_w, crop_h = (
        (round(height * ew / eh), height)
        if width * eh > height * ew
        else (width, round(width * eh / ew))
    )
    left, top = (width - crop_w) // 2, (height - crop_h) // 2
    out = io.BytesIO()
    image.convert("RGB").resize(
        size, Image.Resampling.LANCZOS, box=(left, top, left + crop_w, top + crop_h)
    ).save(out, format="PNG")
    return out.getvalue()


class FakeArtArrange:
    def __init__(self, fake: FakeArtLibrary) -> None:
        self._f = fake

    def actor(self, name: str) -> Actor:
        return {"admin": ADMIN, "helper": HELPER, "system": SYSTEM}[name]

    def art_on(self, on: bool = True) -> None:
        self._f._art_on = on

    def meta_key(self, on: bool = True) -> None:
        self._f._key = on

    def cap(self, n: int) -> None:
        self._f._cap = n

    def running(self, on: bool = True) -> None:
        self._f._running = on

    def script_provider(self, *results: ProviderResult) -> None:
        self._f._provider.queue.extend(results)

    def provider_calls(self) -> int:
        return self._f._provider.calls

    def add_plant(self, species_key: str | None) -> PlantId:
        f = self._f
        pid = PlantId(len(f._plants) + 1)
        f._plants[pid] = _Plant(species_key)
        return pid

    def archive_plant(self, plant_id: PlantId) -> None:
        self._f._plants[plant_id].archived = True

    def bump_style(self) -> None:
        self._f._style += 1

    def delete_file(self, asset_id: ArtAssetId) -> None:
        row = self._f._row(asset_id)
        assert row.path is not None
        row.path.unlink()

    def events(self, event_type: str) -> tuple[dict[str, Any], ...]:
        return tuple(p for t, p in self._f.events if t == event_type)

    def art_dir(self) -> Path:
        return self._f._dir / "art"


class FakeArtLibrary:
    def __init__(self, clock: Clock, data_dir: Path) -> None:
        self._clock = clock
        self._dir = data_dir.resolve()
        self._rows: list[_Row] = []
        self._plants: dict[PlantId, _Plant] = {}
        self._provider = _Provider()
        self._art_on = True
        self._key = True
        self._cap = DEFAULT_CAP
        self._running = False
        self._style = 1
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.arrange = FakeArtArrange(self)

    # --- helpers ---------------------------------------------------------------------------
    def _row(self, asset_id: ArtAssetId) -> _Row:
        for r in self._rows:
            if r.asset.asset_id == asset_id:
                return r
        raise NotFound("art_asset", asset_id)

    def _of_key(self, key: str) -> list[_Row]:
        return [r for r in self._rows if r.asset.key == key]

    def _served(self, key: str) -> _Row | None:
        approved = [r for r in self._of_key(key) if r.asset.state is ArtState.approved]
        return max(approved, key=lambda r: r.asset.version, default=None)

    def _style_version(self) -> str:
        return f"style-{self._style}"

    def _catalogue(self) -> list[str]:
        species = sorted(
            {p.species_key for p in self._plants.values() if p.species_key and not p.archived}
        )
        keys = [f"species:{s}" for s in species]
        keys += [f"ui:{a}.{n}" for a, n in UI_ASSETS]
        keys += [f"backdrop:{i}" for i in range(1, BACKDROP_COUNT + 1)]
        keys += [f"avatar:{i}" for i in range(1, AVATAR_CANDIDATES + 1)]
        keys += [f"splash:{i}" for i in range(1, SPLASH_CANDIDATES + 1)]
        return keys

    def _missing(self) -> list[str]:
        blocked = (ArtState.pending, ArtState.approved, ArtState.rejected)
        return [
            k
            for k in self._catalogue()
            if not any(r.asset.state in blocked for r in self._of_key(k))
        ]

    def _generated(self) -> int:
        return sum(r.asset.state is not ArtState.failed for r in self._rows)

    def _gate(self, actor: Actor) -> None:
        if actor.kind is not ActorKind.admin:
            raise PermissionDenied("generate", actor.kind)

    def _gate_rest(self) -> None:
        if not self._key:
            raise Refused("no_key")
        if not self._art_on:
            raise Refused("art_off")
        if self._running:
            raise Refused("already_running")
        if self._generated() >= self._cap:
            raise Refused("cap_reached", f"{self._generated()} of {self._cap} images generated")

    def _usage(self) -> ArtUsage:
        generated = self._generated()
        return ArtUsage(
            generated=generated,
            cap=self._cap,
            cost_usd=sum((r.asset.cost_usd for r in self._rows), Decimal(0)),
            pending=sum(r.asset.state is ArtState.pending for r in self._rows),
            missing=len(self._missing()),
            key_configured=self._key,
            art_on=self._art_on,
            generation_available=self._key and self._art_on and generated < self._cap,
            portrait_available=False,
        )

    def _attempt(self, key: str) -> ArtAsset:
        """One key: provider call, output check, one retry on a rejected result; stored row either way."""
        kind = asset_kind(key)
        version = max((r.asset.version for r in self._of_key(key)), default=0) + 1
        now: datetime = self._clock.now()
        data: bytes | None = None
        for _ in range(2):
            try:
                candidate = self._provider.generate(key, version, kind)
            except _ProviderError:
                break
            if _check_output(candidate, kind):
                data = candidate
                break
        asset_id = ArtAssetId(len(self._rows) + 1)
        if data is None:
            asset = ArtAsset(
                asset_id=asset_id,
                key=AssetKey(key),
                version=version,
                kind=kind,
                style_version=self._style_version(),
                state=ArtState.failed,
                sha256=None,
                cost_usd=Decimal(0),
                telegram_file_id=None,
                created_at=now,
                decided_by=None,
                decided_at=None,
            )
            self._rows.append(_Row(asset, None))
            return asset
        data = _fit(data, ART_SIZES[kind])
        sha = hashlib.sha256(data).hexdigest()
        path = self._dir / "art" / sha[:2] / f"{sha}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        asset = ArtAsset(
            asset_id=asset_id,
            key=AssetKey(key),
            version=version,
            kind=kind,
            style_version=self._style_version(),
            state=ArtState.pending,
            sha256=sha,
            cost_usd=ART_IMAGE_COST_USD,
            telegram_file_id=None,
            created_at=now,
            decided_by=None,
            decided_at=None,
        )
        self._rows.append(_Row(asset, path))
        return asset

    def _run(self, keys: list[str]) -> GenerationReport:
        generated: list[ArtAsset] = []
        failed: list[AssetKey] = []
        at_cap = on_errors = False
        streak = 0
        for key in keys:
            if self._generated() >= self._cap:
                at_cap = True
                break
            asset = self._attempt(key)
            if asset.state is ArtState.failed:
                failed.append(asset.key)
                streak += 1
                if streak >= PROVIDER_FAILURE_STOP:
                    on_errors = True
                    break
            else:
                streak = 0
                generated.append(asset)
        return GenerationReport(
            generated=tuple(generated),
            failed=tuple(failed),
            stopped_at_cap=at_cap,
            stopped_on_errors=on_errors,
            usage=self._usage(),
        )

    # --- protocol --------------------------------------------------------------------------
    async def get(self, key: AssetKey) -> ArtImage | None:
        kind = asset_kind(key)
        if not self._art_on:
            return None
        row = self._served(key)
        if row is None or row.path is None or not row.path.exists():
            return None
        assert row.asset.sha256 is not None
        width, height = ART_SIZES[kind]
        return ArtImage(
            asset_id=row.asset.asset_id,
            key=row.asset.key,
            version=row.asset.version,
            kind=kind,
            path=row.path,
            sha256=row.asset.sha256,
            width=width,
            height=height,
            telegram_file_id=row.asset.telegram_file_id,
        )

    async def pending(self) -> tuple[PendingArt, ...]:
        rows = sorted(
            (r for r in self._rows if r.asset.state is ArtState.pending),
            key=lambda r: (r.asset.created_at, r.asset.key),
        )
        out = []
        for r in rows:
            assert r.path is not None
            served = self._served(r.asset.key)
            out.append(
                PendingArt(
                    asset=r.asset,
                    path=r.path,
                    served_asset_id=served.asset.asset_id if served else None,
                    note=APPROVAL_NOTE,
                )
            )
        return tuple(out)

    def _decide(self, actor: Actor, asset_id: ArtAssetId, target: ArtState) -> ArtAsset:
        if actor.kind is not ActorKind.admin:
            raise PermissionDenied(target.value, actor.kind)
        row = self._row(asset_id)
        if row.asset.state is target:
            return row.asset
        if row.asset.state is not ArtState.pending:
            raise Refused("not_pending")
        row.asset = row.asset.model_copy(
            update={"state": target, "decided_by": actor.member_id, "decided_at": self._clock.now()}
        )
        if target is ArtState.rejected:
            path = row.path
            row.path = None
            if path is not None and not any(r.path == path for r in self._rows):
                path.unlink(missing_ok=True)
        self.events.append(
            (
                "art_asset_decided",
                {"key": row.asset.key, "version": row.asset.version, "state": target.value},
            )
        )
        return row.asset

    async def approve(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset:
        return self._decide(actor, asset_id, ArtState.approved)

    async def reject(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset:
        return self._decide(actor, asset_id, ArtState.rejected)

    async def generate_missing(self, actor: Actor) -> GenerationReport:
        self._gate(actor)
        self._gate_rest()
        return self._run(self._missing())

    async def regenerate(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset:
        self._gate(actor)
        key = self._row(asset_id).asset.key
        self._gate_rest()
        if any(r.asset.state is ArtState.pending for r in self._of_key(key)):
            raise Refused("already_pending")
        if key not in self._catalogue():
            raise Refused("not_in_catalogue")
        return self._attempt(key)

    async def restyle(self, actor: Actor) -> GenerationReport:
        self._gate(actor)
        self._gate_rest()
        keys = []
        for key in self._catalogue():
            served = self._served(key)
            pending = any(r.asset.state is ArtState.pending for r in self._of_key(key))
            if (
                served is not None
                and served.asset.style_version != self._style_version()
                and not pending
            ):
                keys.append(key)
        return self._run(keys)

    async def usage(self) -> ArtUsage:
        return self._usage()

    async def disclosure(self, *, lang: Language = Language.en) -> str | None:
        return DISCLOSURE_TEXT[lang] if self._art_on and self._key else None

    async def set_file_id(self, asset_id: ArtAssetId, file_id: str | None) -> None:
        row = self._row(asset_id)
        row.asset = row.asset.model_copy(update={"telegram_file_id": file_id})

    async def verify_store(self) -> ArtStoreReport:
        problems = []
        checked = 0
        for r in self._rows:
            if r.path is None:
                continue
            checked += 1
            if not r.path.exists():
                problems.append(
                    ArtFileProblem(asset_id=r.asset.asset_id, key=r.asset.key, problem="missing")
                )
            elif hashlib.sha256(r.path.read_bytes()).hexdigest() != r.asset.sha256:
                problems.append(
                    ArtFileProblem(
                        asset_id=r.asset.asset_id, key=r.asset.key, problem="hash_mismatch"
                    )
                )
        return ArtStoreReport(checked=checked, problems=tuple(problems), ok=not problems)


def _check(fake: FakeArtLibrary) -> ArtLibrary:
    return fake
