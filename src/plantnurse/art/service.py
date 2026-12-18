"""ArtService: the ArtLibrary of art.md on SQLite and the content-addressed file store.

Every generated image is stored as pending and waits for the admin; nothing is served before approval.
The output check (imagecheck.py) cannot see stray letters, numbers, watermarks or unsuitable content,
so the admin's approval is the only gate for those.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.art import constants as C
from plantnurse.art.files import hash_file, relative_name, sha256_hex, write_atomic
from plantnurse.art.imagecheck import check_image, fit_to_size
from plantnurse.art.prompts import prompt_for, prompt_hash
from plantnurse.art.provider import ArtProvider, ProviderError
from plantnurse.clock import Clock
from plantnurse.config import DEFAULTS
from plantnurse.container import Database
from plantnurse.db.models.art import ArtAssetRow
from plantnurse.domain.actor import Actor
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
    ArtStoreReport,
    ArtUsage,
    GenerationReport,
    PendingArt,
    asset_kind,
)
from plantnurse.domain.enums import ActorKind, ArtState, Language
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.events import ArtAssetDecidedEvent
from plantnurse.domain.ids import ArtAssetId, AssetKey, MemberId
from plantnurse.domain.services import Household, Inventory
from plantnurse.events import emit

logger = logging.getLogger(__name__)

_COUNTED = (ArtState.pending, ArtState.approved, ArtState.rejected)  # states of a stored image


class ArtService:
    def __init__(
        self,
        *,
        db: Database,
        clock: Clock,
        data_dir: Path,
        art_dir: Path,
        provider: ArtProvider,
        household: Callable[[], Household],
        inventory: Callable[[], Inventory],
        has_key: Callable[[], bool],
        cap: int = DEFAULTS.art_image_cap,
        style_version: str = C.STYLE_VERSION,
    ) -> None:
        self._db = db
        self._clock = clock
        self._data_dir = data_dir.resolve()
        self._art_dir = art_dir.resolve()
        self._provider = provider
        self._household = household
        self._inventory = inventory
        self._has_key = has_key
        self.cap = cap
        self.style_version = style_version
        self._busy = False  # another generation call is still running

    @asynccontextmanager
    async def _read(self) -> AsyncIterator[AsyncSession]:
        """A read-only session whose rows stay readable after it closes (its rollback would expire them)."""
        async with self._db.session() as session:
            try:
                yield session
            finally:
                session.expunge_all()

    # -- reads -----------------------------------------------------------------------------------

    async def get(self, key: AssetKey) -> ArtImage | None:
        kind = asset_kind(key)
        if not await self._art_on():
            return None
        async with self._read() as session:
            row = await self._served(session, key)
        if row is None or row.path is None or row.sha256 is None:
            return None
        path = self._absolute(row.path)
        if not path.exists():
            return None
        width, height = ART_SIZES[kind]
        return ArtImage(
            asset_id=ArtAssetId(row.id),
            key=AssetKey(row.key),
            version=row.version,
            kind=kind,
            path=path,
            sha256=row.sha256,
            width=width,
            height=height,
            telegram_file_id=row.telegram_file_id,
        )

    async def pending(self) -> tuple[PendingArt, ...]:
        async with self._read() as session:
            rows = (
                await session.scalars(
                    select(ArtAssetRow)
                    .where(ArtAssetRow.state == ArtState.pending)
                    .order_by(ArtAssetRow.created_at, ArtAssetRow.key)
                )
            ).all()
            out = []
            for row in rows:
                assert row.path is not None
                served = await self._served(session, row.key)
                out.append(
                    PendingArt(
                        asset=_asset(row),
                        path=self._absolute(row.path),
                        served_asset_id=ArtAssetId(served.id) if served else None,
                        note=APPROVAL_NOTE,
                    )
                )
        return tuple(out)

    async def usage(self) -> ArtUsage:
        art_on = await self._art_on()
        missing = len(await self._missing())
        async with self._read() as session:
            generated = await self._generated(session)
            pending = await session.scalar(
                select(func.count()).where(ArtAssetRow.state == ArtState.pending)
            )
            costs = (await session.scalars(select(ArtAssetRow.cost_usd))).all()
        key = self._has_key()
        return ArtUsage(
            generated=generated,
            cap=self.cap,
            cost_usd=sum((Decimal(c) for c in costs), Decimal(0)),
            pending=pending or 0,
            missing=missing,
            key_configured=key,
            art_on=art_on,
            generation_available=key and art_on and generated < self.cap,
            portrait_available=C.PORTRAIT_TERMS is not None and key and art_on,
        )

    async def disclosure(self, *, lang: Language = Language.en) -> str | None:
        return DISCLOSURE_TEXT[lang] if self._has_key() and await self._art_on() else None

    async def verify_store(self) -> ArtStoreReport:
        async with self._read() as session:
            rows = (
                await session.scalars(select(ArtAssetRow).where(ArtAssetRow.path.is_not(None)))
            ).all()
        problems = []
        for row in rows:
            assert row.path is not None
            actual = await asyncio.to_thread(hash_file, self._absolute(row.path))
            if actual is None:
                problem = "missing"
            elif actual != row.sha256:
                problem = "hash_mismatch"
            else:
                continue
            problems.append(
                ArtFileProblem(
                    asset_id=ArtAssetId(row.id),
                    key=AssetKey(row.key),
                    problem=problem,
                )
            )
        return ArtStoreReport(checked=len(rows), problems=tuple(problems), ok=not problems)

    async def set_file_id(self, asset_id: ArtAssetId, file_id: str | None) -> None:
        async with self._db.transaction() as session:
            row = await session.get(ArtAssetRow, asset_id)
            if row is None:
                raise NotFound("art_asset", asset_id)
            row.telegram_file_id = file_id

    # -- decisions -------------------------------------------------------------------------------

    async def approve(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset:
        return await self._decide(actor, asset_id, ArtState.approved)

    async def reject(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset:
        return await self._decide(actor, asset_id, ArtState.rejected)

    async def _decide(self, actor: Actor, asset_id: ArtAssetId, target: ArtState) -> ArtAsset:
        _require_admin(actor, target.value)
        delete: Path | None = None
        async with self._db.transaction() as session:
            row = await session.get(ArtAssetRow, asset_id)
            if row is None:
                raise NotFound("art_asset", asset_id)
            if row.state is target:
                return _asset(row)  # an unchanged repeat: no change, no event
            if row.state is not ArtState.pending:
                raise Refused("not_pending")
            row.state = target
            row.decided_by = actor.member_id
            row.decided_at = self._clock.now()
            if target is ArtState.rejected and row.path is not None:
                path, row.path = row.path, None
                shared = await session.scalar(
                    select(func.count()).where(
                        ArtAssetRow.sha256 == row.sha256,
                        ArtAssetRow.path.is_not(None),
                        ArtAssetRow.id != row.id,
                    )
                )
                if not shared:
                    delete = self._absolute(path)
            await emit(
                session,
                ArtAssetDecidedEvent(
                    key=AssetKey(row.key),
                    version=row.version,
                    state=target,
                    occurred_at=self._clock.now(),
                ),
            )
            result = _asset(row)
        if delete is not None:
            await asyncio.to_thread(delete.unlink, missing_ok=True)
        return result

    # -- generation ------------------------------------------------------------------------------

    async def generate_missing(self, actor: Actor) -> GenerationReport:
        _require_admin(actor, "generate_missing")
        await self._begin()
        try:
            return await self._run(await self._missing())
        finally:
            self._busy = False

    async def regenerate(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset:
        _require_admin(actor, "regenerate")
        async with self._read() as session:
            known = await session.get(ArtAssetRow, asset_id)
            key = known.key if known is not None else None
        if key is None:
            raise NotFound("art_asset", asset_id)
        await self._begin()
        try:
            async with self._read() as session:
                has_pending = await session.scalar(
                    select(func.count()).where(
                        ArtAssetRow.key == key, ArtAssetRow.state == ArtState.pending
                    )
                )
            if has_pending:
                raise Refused("already_pending")
            if key not in await self._catalogue():
                raise Refused("not_in_catalogue")
            return await self._attempt(key)
        finally:
            self._busy = False

    async def restyle(self, actor: Actor) -> GenerationReport:
        _require_admin(actor, "restyle")
        await self._begin()
        try:
            keys = []
            async with self._read() as session:
                for key in await self._catalogue():
                    served = await self._served(session, key)
                    pending = await session.scalar(
                        select(func.count()).where(
                            ArtAssetRow.key == key, ArtAssetRow.state == ArtState.pending
                        )
                    )
                    if (
                        served is not None
                        and served.style_version != self.style_version
                        and not pending
                    ):
                        keys.append(key)
            return await self._run(keys)
        finally:
            self._busy = False

    async def _begin(self) -> None:
        """The refusals of art.md rule 6 after the actor check; sets the running flag on success."""
        if not self._has_key():
            raise Refused("no_key")
        if not await self._art_on():
            raise Refused("art_off")
        if self._busy:
            raise Refused("already_running")
        self._busy = True  # no await between the check and the set
        try:
            async with self._read() as session:
                generated = await self._generated(session)
            if generated >= self.cap:
                raise Refused("cap_reached", f"{generated} of {self.cap} images generated")
        except BaseException:
            self._busy = False
            raise

    async def _run(self, keys: list[str]) -> GenerationReport:
        generated: list[ArtAsset] = []
        failed: list[AssetKey] = []
        at_cap = on_errors = False
        streak = 0
        for key in keys:
            async with self._read() as session:
                count = await self._generated(session)
            if count >= self.cap:  # never start an attempt that would pass the cap
                at_cap = True
                break
            if not self._has_key() or not await self._art_on():  # off means no more spend (rule 6)
                break
            asset = await self._attempt(key)
            if asset.state is ArtState.failed:
                failed.append(asset.key)
                streak += 1
                if streak >= C.PROVIDER_FAILURE_STOP:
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
            usage=await self.usage(),
        )

    async def _attempt(self, key: str) -> ArtAsset:
        """One key: the provider, the output check (one retry), then a stored row either way."""
        kind = asset_kind(key)
        size = ART_SIZES[kind]
        prompt = prompt_for(key)
        data: bytes | None = None
        extension = ""
        for attempt in range(2):
            if attempt and (not self._has_key() or not await self._art_on()):
                break  # switched off during the first call: the retry is more spend (rule 6)
            try:
                candidate = await self._provider.generate(prompt, size)
            except ProviderError as exc:  # the provider already retried
                logger.warning("art provider failed", extra={"asset_key": key, "error": str(exc)})
                break
            checked = check_image(candidate, size)
            if checked is not None:
                if (checked.width, checked.height) == size:  # rule 12: the provider's own bytes
                    data, extension = candidate, checked.extension
                else:
                    data = await asyncio.to_thread(fit_to_size, candidate, size)
                    extension = "png"
                break
        sha = path = None
        if data is not None:
            sha = sha256_hex(data)
            file = self._art_dir / relative_name(sha, extension)
            await asyncio.to_thread(write_atomic, file, data)  # the file first, then its row
            path = file.relative_to(self._data_dir).as_posix()
        async with self._db.transaction() as session:
            version = (
                await session.scalar(
                    select(func.max(ArtAssetRow.version)).where(ArtAssetRow.key == key)
                )
                or 0
            ) + 1
            row = ArtAssetRow(
                key=key,
                version=version,
                kind=kind,
                style_version=self.style_version,
                state=ArtState.failed if data is None else ArtState.pending,
                path=path,
                sha256=sha,
                prompt_hash=prompt_hash(prompt, self.style_version),
                cost_usd=str(Decimal(0) if data is None else ART_IMAGE_COST_USD),
                telegram_file_id=None,
                created_at=self._clock.now(),
            )
            session.add(row)
            await session.flush()
            asset = _asset(row)
        logger.info(
            "art asset recorded",
            extra={
                "asset_key": key,
                "version": version,
                "state": asset.state.value,
                "prompt_hash": row.prompt_hash,
            },
        )
        return asset

    # -- catalogue and counts --------------------------------------------------------------------

    async def _catalogue(self) -> list[str]:
        """art.md: species keys ascending, then the interface set, backdrops, avatars, splashes."""
        plants = await self._inventory().plants()
        species = sorted(
            {p.species_key for p in plants if p.species_key and _valid(p.species_key, "species:")}
        )
        keys = [f"species:{s}" for s in species]
        keys += [f"ui:{a}.{n}" for a, n in UI_ASSETS]
        keys += [f"backdrop:{i}" for i in range(1, BACKDROP_COUNT + 1)]
        keys += [f"avatar:{i}" for i in range(1, AVATAR_CANDIDATES + 1)]
        keys += [f"splash:{i}" for i in range(1, SPLASH_CANDIDATES + 1)]
        return keys

    async def _missing(self) -> list[str]:
        """Keys with no pending, approved or rejected version (a failed-only key is missing)."""
        catalogue = await self._catalogue()
        async with self._read() as session:
            have = set(
                (
                    await session.scalars(
                        select(ArtAssetRow.key).where(ArtAssetRow.state.in_(_COUNTED)).distinct()
                    )
                ).all()
            )
        return [k for k in catalogue if k not in have]

    @staticmethod
    async def _generated(session: AsyncSession) -> int:
        return (
            await session.scalar(select(func.count()).where(ArtAssetRow.state.in_(_COUNTED))) or 0
        )

    @staticmethod
    async def _served(session: AsyncSession, key: str) -> ArtAssetRow | None:
        return await session.scalar(
            select(ArtAssetRow)
            .where(ArtAssetRow.key == key, ArtAssetRow.state == ArtState.approved)
            .order_by(ArtAssetRow.version.desc())
            .limit(1)
        )

    async def _art_on(self) -> bool:
        return (await self._household().settings()).art_on

    def _absolute(self, relative: str) -> Path:
        return self._data_dir / relative


def _require_admin(actor: Actor, operation: str) -> None:
    if actor.kind is not ActorKind.admin:
        raise PermissionDenied(operation, actor.kind)


def _valid(value: str, prefix: str) -> bool:
    try:
        asset_kind(prefix + value)
    except ValidationFailed:
        return False
    return True


def _asset(row: ArtAssetRow) -> ArtAsset:
    return ArtAsset(
        asset_id=ArtAssetId(row.id),
        key=AssetKey(row.key),
        version=row.version,
        kind=row.kind,
        style_version=row.style_version,
        state=row.state,
        sha256=row.sha256,
        cost_usd=Decimal(row.cost_usd),
        telegram_file_id=row.telegram_file_id,
        created_at=row.created_at,
        decided_by=MemberId(row.decided_by) if row.decided_by is not None else None,
        decided_at=row.decided_at,
    )
