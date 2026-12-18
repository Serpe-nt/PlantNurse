"""Species knowledge: normalised keys, synonyms, genus-level profiles generated once and stored as classes
(ai-routes.md, protocol SpeciesKnowledge).

A profile is keyed by genus unless the seed row says care differs by species. `get_or_create` generates
at most once per key (route `species_profile`, streamed), bounds the answer, cross-checks it with the seed
row and stores it as version 1; `regenerate_with_note` (admin only) stores the next version and keeps the
old one as history. Refusals and failures fall back to the seed row or the generic profile.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Final, Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, Gateway, RouteResult
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import species as schema
from plantnurse.ai.species_bounds import CURRENT_PROFILE_FENCE_CAP
from plantnurse.ai.species_seed import SeedRow, SeedTable, load_seed, load_synonym_rows
from plantnurse.clock import Clock
from plantnurse.db.models.ai import SpeciesProfileRow, SpeciesSynonymRow
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import ProfileFlagCode, SpeciesProfile, SpeciesProfileOutput
from plantnurse.domain.canonical import canonical_json
from plantnurse.domain.enums import ActorKind, Route
from plantnurse.domain.errors import (
    AIError,
    AIUnavailable,
    PermissionDenied,
    Refused,
    ValidationFailed,
)
from plantnurse.domain.events import SpeciesProfileChangedEvent
from plantnurse.domain.ids import ProfileId, SpeciesKey
from plantnurse.events import Event, TxSource
from plantnurse.events import emit as emit_event

logger = logging.getLogger(__name__)

MAX_NOTE_CHARS: Final = FENCE_CAPS["admin_note"]  # 500: the admin's note, in characters
# an apostrophe between two Cyrillic letters belongs to the word (Сансев'єрія, м'ясна): gone before quotes are
# cut. Latin stays a quote ("Ficus benghalensis'Audrey'" is a cultivar).
_WORD_APOSTROPHE = re.compile(r"(?<=[\u0400-\u04ff])['\u2019\u02bc](?=[\u0400-\u04ff])")
# quotes of any typography: ASCII, curly, low-9 and guillemets (Ukrainian cultivars are written «Таї»)
_QUOTE = r"""['"`\u00b4\u2018\u2019\u201a\u201c\u201d\u201e\u00ab\u00bb\u2039\u203a]"""
_QUOTED = re.compile(f"{_QUOTE}.*?{_QUOTE}")
_TOKEN = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")  # letters of any script
_NOT_AN_EPITHET = frozenset({"sp", "spp", "cf", "aff", "var", "subsp", "ssp", "hybrid", "hort"})

type Emit = Callable[[AsyncSession, Event], Awaitable[int]]
type Reason = Literal["generated", "regenerated", "seed_loaded"]


def _fold_char(ch: str) -> str:
    """A Latin letter without its accent; any other letter unchanged.
    Only letters fold. Any other character (a symbol such as the trademark or numero sign, a superscript digit)
    is a separator, as it is in the tokens; it never becomes letters or digits. A mark and the hyphen stay
    (`normalise` drops the marks first)."""
    if ch != "-" and unicodedata.category(ch)[0] not in "LM":
        return " "
    decomposed = unicodedata.normalize("NFKD", ch)
    return decomposed.encode("ascii", "ignore").decode("ascii") if decomposed[0].isascii() else ch


def normalise(name: str) -> str:
    """Rule 1: lower case, quoted cultivar names and the hybrid sign gone, words after the species
    epithet dropped, single spaces: a genus, or a genus and its epithet. Latin letters lose their accents
    (so keys that were ASCII stay the same); letters of other scripts (Cyrillic) are kept as they are.
    `""` when nothing is left."""
    # NFC first: a decomposed letter (i + U+0308) must be one Cyrillic letter when the apostrophe rule looks at it
    composed = unicodedata.normalize("NFC", name)
    text = _QUOTED.sub(" ", _WORD_APOSTROPHE.sub("", composed).replace("\u00d7", " "))
    # a mark left after NFC (a stress mark: no precomposed letter) is not part of the word's letters: it is
    # dropped, so it neither splits the word nor makes a second key for it
    text = "".join(
        _fold_char(c)
        for c in unicodedata.normalize("NFC", text)
        if unicodedata.category(c)[0] != "M"
    ).casefold()
    tokens = [t for t in _TOKEN.findall(text) if t != "x"]
    if not tokens:
        return ""
    epithet = tokens[1] if len(tokens) > 1 and len(tokens[1]) > 1 else ""
    if epithet in _NOT_AN_EPITHET:
        epithet = ""
    return f"{tokens[0]} {epithet}".strip()[:64].rstrip("- ")


class SqlSpeciesKnowledge:
    def __init__(
        self,
        *,
        db: TxSource,
        gateway: Gateway,
        clock: Clock,
        seed: SeedTable | None = None,
        binding: Binding | None = None,
        emit: Emit = emit_event,
    ) -> None:
        self._db = db
        self._gateway = gateway
        self._clock = clock
        self._seed = seed or load_seed()
        self._binding = binding or Binding(
            load_prompt(PROMPT_SHARED),
            latest_prompt(ROUTES[Route.species_profile].prompt_name),
            schema.OUTPUT_MODEL,
        )
        self._emit = emit
        self._synonyms: dict[str, str] | None = None
        self._ready = asyncio.Lock()
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    # -- the protocol ----------------------------------------------------------------------------
    def generic_profile(self) -> SpeciesProfile:
        return schema.generic_profile()

    async def resolve(self, name: str) -> SpeciesKey | None:
        key = normalise(name)
        if not key:
            return None
        synonyms = await self._synonym_map()
        genus, _, rest = key.partition(" ")
        if key in synonyms:
            return SpeciesKey(synonyms[key])
        if genus not in synonyms:
            return SpeciesKey(key)
        # a longer synonym can push the key past the 64 characters of a SpeciesKey: cut it as normalise does
        return SpeciesKey(f"{synonyms[genus]} {rest}".strip()[:64].rstrip("- "))

    async def get(self, species_key: SpeciesKey) -> SpeciesProfile | None:
        return await self._current(self._seed.profile_key(str(species_key)))

    async def get_or_create(self, name: str) -> SpeciesProfile:
        return (await self.ensure(name))[0]

    async def ensure(self, name: str) -> tuple[SpeciesProfile, bool]:
        """`get_or_create` and whether the service was down (AIUnavailable). The retry sweep stops on an
        outage but goes on past a key the service refuses or rejects every time."""
        key = await self.resolve(name)
        if key is None:
            raise ValidationFailed("name", "empty")
        if key == schema.GENERIC_KEY:
            return self.generic_profile(), False  # no reliable genus: no call
        profile_key = self._seed.profile_key(key)
        if (found := await self._current(profile_key)) is not None:
            return found, False
        async with self._locks[profile_key]:  # concurrent callers make one API call
            if (found := await self._current(profile_key)) is not None:
                return found, False
            seed = self._seed.row_for(profile_key)
            try:
                return await self._generate(profile_key, seed), False
            except (
                AIError
            ) as exc:  # unavailable or rejected: nothing stored, the next call tries again
                logger.warning(
                    "species profile not generated", extra={"error_type": type(exc).__name__}
                )
                return schema.fallback_profile(profile_key, seed, "generation_failed"), isinstance(
                    exc, AIUnavailable
                )

    async def regenerate_with_note(self, name: str, note: str, actor: Actor) -> SpeciesProfile:
        """The only regeneration entry point: admin only, the note fenced and capped, a new version."""
        if actor.kind is not ActorKind.admin:
            raise PermissionDenied("regenerate_with_note", actor.kind)
        if not note.strip():
            raise ValidationFailed("note", "empty")
        if len(note) > MAX_NOTE_CHARS:
            raise ValidationFailed("note", "too_long")
        key = await self.resolve(name)
        if key is None or key == schema.GENERIC_KEY:
            raise ValidationFailed("name", "empty")
        profile_key = self._seed.profile_key(key)
        seed = self._seed.row_for(profile_key)
        async with self._locks[profile_key]:
            current = await self._current(profile_key)
            result, repair = await self._call(profile_key, seed, current, note)
            out = result.output
            if not result.ok or not isinstance(out, SpeciesProfileOutput):
                raise Refused("regeneration_failed", detail=result.outcome)
            if not out.recognised:
                raise Refused("regeneration_failed", detail="not_recognised")
            profile = self._from_output(profile_key, out, seed, repair)
            return await self._store(profile, "regenerated", result, admin_note=note)

    # -- startup ---------------------------------------------------------------------------------
    async def load_synonyms(self) -> None:
        """Load synonyms.csv into species_synonyms (insert-or-ignore) and refresh the in-memory map."""
        rows = [
            {"synonym": r.synonym, "species_key": r.species_key, "source": r.source}
            for r in load_synonym_rows()
        ]
        async with self._db.transaction() as session:
            await session.execute(
                insert(SpeciesSynonymRow)
                .values(rows)
                .on_conflict_do_nothing(index_elements=["synonym"])
            )
        async with self._db.session() as session:
            stored = (await session.execute(select(SpeciesSynonymRow))).scalars()
            self._synonyms = {r.synonym: r.species_key for r in stored}

    async def _synonym_map(self) -> dict[str, str]:
        """Synonyms are loaded before the first call is served (rule 13), at startup or lazily here."""
        if self._synonyms is None:
            async with self._ready:
                if self._synonyms is None:
                    await self.load_synonyms()
        assert self._synonyms is not None
        return self._synonyms

    # -- generation ------------------------------------------------------------------------------
    @staticmethod
    def _input(profile_key: str, current: SpeciesProfile | None, note: str | None) -> str:
        name = fence("species_name", "user", profile_key.capitalize(), FENCE_CAPS["species_name"])
        lines = [f"Name: {name}", f"Level: {schema.level_of(profile_key).value}"]
        if current is not None:
            shown = current.model_dump(mode="json", exclude={"profile_id", "version", "created_at"})
            text = canonical_json(shown).decode()
            lines.append(
                "Current profile: "
                + fence("current_profile", "model", text, CURRENT_PROFILE_FENCE_CAP)
            )
        if note is not None:
            lines.append("Admin note: " + fence("admin_note", "user", note, MAX_NOTE_CHARS))
        return "\n".join(lines)

    async def _call(
        self,
        profile_key: str,
        seed: SeedRow | None,
        current: SpeciesProfile | None,
        note: str | None,
    ) -> tuple[RouteResult, schema.Repair]:
        repair = schema.Repair(seed)
        result = await self._gateway.run(
            Route.species_profile,
            Parts(input_text=self._input(profile_key, current, note)),
            binding=self._binding,
            postprocess=repair.postprocess,
        )
        return result, repair

    @staticmethod
    def _from_output(
        profile_key: str, out: SpeciesProfileOutput, seed: SeedRow | None, repair: schema.Repair
    ) -> SpeciesProfile:
        checked, seed_flags = schema.seed_check(out, seed)
        return schema.profile_from_output(profile_key, checked, seed, (*repair.flags, *seed_flags))

    async def _generate(self, profile_key: str, seed: SeedRow | None) -> SpeciesProfile:
        result, repair = await self._call(profile_key, seed, None, None)
        out = result.output
        if result.ok and isinstance(out, SpeciesProfileOutput):
            if out.recognised:
                profile = self._from_output(profile_key, out, seed, repair)
                return await self._store(profile, "generated", result)
            profile = schema.fallback_profile(profile_key, None, "not_recognised")
        else:
            code: ProfileFlagCode = (
                "generation_refused" if result.outcome == "refused" else "generation_failed"
            )
            profile = schema.fallback_profile(profile_key, seed, code)
        return await self._store(profile, "seed_loaded", result)

    # -- storage ---------------------------------------------------------------------------------
    async def _current(self, profile_key: str) -> SpeciesProfile | None:
        async with self._db.session() as session:
            row = (
                await session.execute(
                    select(SpeciesProfileRow).where(
                        SpeciesProfileRow.species_key == profile_key,
                        SpeciesProfileRow.is_current.is_(True),
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            return SpeciesProfile.model_validate(row.profile).model_copy(
                update={
                    "profile_id": ProfileId(row.id),
                    "version": row.version,
                    "created_at": row.created_at,
                }
            )

    async def _store(
        self,
        profile: SpeciesProfile,
        reason: Reason,
        result: RouteResult,
        *,
        admin_note: str | None = None,
    ) -> SpeciesProfile:
        """Store `profile` as the next current version; the old current one becomes history. The
        profile-changed event is written in the same transaction."""
        now = self._clock.now()
        key = str(profile.species_key)
        async with self._db.transaction() as session:
            latest = (
                await session.execute(
                    select(func.max(SpeciesProfileRow.version)).where(
                        SpeciesProfileRow.species_key == key
                    )
                )
            ).scalar()
            version = (latest or 0) + 1
            await session.execute(
                update(SpeciesProfileRow)
                .where(SpeciesProfileRow.species_key == key, SpeciesProfileRow.is_current.is_(True))
                .values(is_current=False, superseded_at=now)
            )
            row = SpeciesProfileRow(
                species_key=key,
                version=version,
                is_current=True,
                level=profile.level,
                source=profile.source,
                profile=profile.model_dump(mode="json"),
                light_class=profile.light_class,
                sun_tolerance=profile.sun_tolerance,
                watering_sensitivity=profile.watering_sensitivity,
                reviewed=profile.reviewed,
                flags=[f.model_dump(mode="json") for f in profile.flags],
                prompt_version_shared=self._binding.a.version,
                prompt_version_route=self._binding.r.version,
                schema_hash=schema.wire()[1],
                model=result.served_model,
                admin_note=admin_note,
                created_at=now,
                superseded_at=None,
            )
            session.add(row)
            await session.flush()
            await self._emit(
                session,
                SpeciesProfileChangedEvent(
                    occurred_at=now, species_key=SpeciesKey(key), version=version, reason=reason
                ),
            )
            profile_id = row.id
        return profile.model_copy(
            update={"profile_id": ProfileId(profile_id), "version": version, "created_at": now}
        )
