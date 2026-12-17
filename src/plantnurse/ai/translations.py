"""Translations: English texts shown in Ukrainian, translated once and reused (i18n.md section 5).

`show` and `request` never call a model: they read and queue. The job `ai.translate` sends the queued
texts to route `translate` in batches. Everything stored and everything sent is English; only the
translation column holds Ukrainian. A text that fails stays English until the next `GLOSSARY_VERSION`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import anthropic
from sqlalchemy import select, update
from sqlalchemy.dialects.sqlite import insert

from plantnurse.ai.gateway import NO_CONTEXT, Gateway
from plantnurse.ai.layout import Parts
from plantnurse.clock import Clock
from plantnurse.db.models.ai import TranslationRow
from plantnurse.domain.ai import TranslateOutput
from plantnurse.domain.enums import Language, Route
from plantnurse.domain.errors import AIError, AIRequestRejected
from plantnurse.events import TxSource

logger = logging.getLogger(__name__)

# --- starting values and constants (i18n.md section 5) -----------------------------------------------
GLOSSARY_VERSION: Final = (
    1  # raise it after a glossary correction: every text translates again once
)
BATCH_MAX_ITEMS: Final = 50  # contract: items in one batch
BATCH_MAX_UNITS: Final = (
    8_000  # contract: UTF-16 units of source text in a batch; a longer text goes alone
)
GROWTH_PERCENT: Final = 150  # contract: a translation is at most 1.5 times its English length ...
GROWTH_EXTRA_UNITS: Final = 40  # ... plus 40 UTF-16 units
MAX_TRIES: Final = (
    3  # contract: a batch is tried at most 3 times; a row with this many attempts is failed
)
JOB_SECONDS: Final = 120  # starting value: how often the job ai.translate looks at the queue
# -------------------------------------------------------------------------------------------------------

_FENCE = re.compile(r"<data\b[^>]*>.*?</data>", re.DOTALL)
_PLACEHOLDER = re.compile(r"\{[^{}]*\}")
_TAG = re.compile(r"</?[A-Za-z][^<>]*>")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_JSON_ESCAPES = (("&", "\x5cu0026"), ("<", "\x5cu003c"), (">", "\x5cu003e"))


def utf16_units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def source_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def max_units(english: str) -> int:
    """The longest a translation of the English text may be, in UTF-16 units (rounded down)."""
    return (utf16_units(english) * GROWTH_PERCENT) // 100 + GROWTH_EXTRA_UNITS


type Signature = tuple[
    frozenset[str], frozenset[str], frozenset[str], frozenset[str], frozenset[str]
]


def signature(text: str) -> Signature:
    """What a translation must keep: fenced user text, {placeholders}, HTML tags, numbers, emoji.
    A decimal comma and a decimal point are the same number."""
    fences = frozenset(_FENCE.findall(text))
    rest = _FENCE.sub(" ", text)
    placeholders = frozenset(_PLACEHOLDER.findall(rest))
    rest = _PLACEHOLDER.sub(" ", rest)
    tags = frozenset(_TAG.findall(rest))
    rest = _TAG.sub(" ", rest)
    numbers = frozenset(n.replace(",", ".") for n in _NUMBER.findall(rest))
    emoji = frozenset(c for c in rest if unicodedata.category(c) == "So")
    return fences, placeholders, tags, numbers, emoji


def acceptable(english: str, translated: str) -> bool:
    """The per-item checks of i18n.md 5 rule 3: not empty, not too long, the same things kept."""
    return (
        bool(translated.strip())
        and utf16_units(translated) <= max_units(english)
        and signature(translated) == signature(english)
    )


def batches(sources: Sequence[str]) -> list[list[int]]:
    """Positions of the sources grouped in order: at most BATCH_MAX_ITEMS items and BATCH_MAX_UNITS units
    per batch; a text that alone passes the units limit gets a batch of its own."""
    out: list[list[int]] = []
    current: list[int] = []
    units = 0
    for position, text in enumerate(sources):
        size = utf16_units(text)
        if size > BATCH_MAX_UNITS:  # goes alone
            if current:
                out.append(current)
            out.append([position])
            current, units = [], 0
            continue
        if current and (len(current) >= BATCH_MAX_ITEMS or units + size > BATCH_MAX_UNITS):
            out.append(current)
            current, units = [], 0
        current.append(position)
        units += size
    if current:
        out.append(current)
    return out


def request_text(sources: Sequence[str]) -> str:
    """The input of one batch: JSON items inside a data element. "<", ">" and "&" are written as JSON
    escapes, so no source text can close the element or open a tag, and no text is cut or altered."""
    items = [{"id": i, "text": text} for i, text in enumerate(sources, start=1)]
    payload = json.dumps({"items": items}, ensure_ascii=False, sort_keys=True)
    for char, escape in _JSON_ESCAPES:
        payload = payload.replace(char, escape)
    return f'<data label="items" source="model">{payload}</data>'


def _timed_out(error: AIError) -> bool:
    """The gateway raises AIUnavailable from the SDK's own timeout error."""
    return isinstance(error.__cause__, anthropic.APITimeoutError)


@dataclass(frozen=True)
class Queued:
    id: int
    source: str
    attempts: int


@dataclass
class JobReport:
    """What one run of the job did (the tests read it; the job logs counts only)."""

    calls: int = 0
    translated: int = 0
    failed: int = 0
    stopped: bool = (
        False  # an outage ended the run; only a timeout counted a try (one for each item)
    )


class SqlTranslations:
    def __init__(
        self,
        *,
        db: TxSource,
        gateway: Gateway,
        clock: Clock,
        glossary_version: int = GLOSSARY_VERSION,
    ) -> None:
        self._db = db
        self._gateway = gateway
        self._clock = clock
        self._version = glossary_version

    # -- the Translations protocol -------------------------------------------------------------
    async def show(self, lang: Language, texts: Sequence[str]) -> tuple[str, ...]:
        """Each text in the language: English for English (no read); else the stored translation, or the
        English text, which is then queued. Never calls a model."""
        if lang is Language.en or not texts:
            return tuple(texts)
        wanted = {source_hash(t): t for t in texts if t.strip()}
        found = await self._rows(lang, list(wanted))
        await self._queue(lang, [t for h, t in wanted.items() if h not in found])
        out: list[str] = []
        for text in texts:
            stored = found.get(source_hash(text)) if text.strip() else None
            out.append(text if stored is None else stored)
        return tuple(out)

    async def request(self, lang: Language, texts: Sequence[str]) -> None:
        """Queue the texts that have no row yet (a stored, queued or failed text is left alone)."""
        if lang is Language.en:
            return
        wanted = {source_hash(t): t for t in texts if t.strip()}
        if not wanted:
            return
        found = await self._rows(lang, list(wanted))
        await self._queue(lang, [t for h, t in wanted.items() if h not in found])

    # -- reading and writing rows --------------------------------------------------------------
    async def _rows(self, lang: Language, hashes: Sequence[str]) -> dict[str, str | None]:
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(TranslationRow.source_hash, TranslationRow.text).where(
                        TranslationRow.language == lang,
                        TranslationRow.glossary_version == self._version,
                        TranslationRow.source_hash.in_(list(hashes)),
                    )
                )
            ).all()
        return {row.source_hash: row.text for row in rows}

    async def _queue(self, lang: Language, texts: Sequence[str]) -> None:
        if not texts:
            return
        now = self._clock.now()
        async with self._db.transaction() as session:
            for text in texts:
                await session.execute(
                    insert(TranslationRow)
                    .values(
                        language=lang,
                        source_hash=source_hash(text),
                        glossary_version=self._version,
                        source=text,
                        text=None,
                        model=None,
                        attempts=0,
                        created_at=now,
                        translated_at=None,
                    )
                    .on_conflict_do_nothing(
                        index_elements=["language", "source_hash", "glossary_version"]
                    )
                )

    async def queued(self, lang: Language) -> tuple[Queued, ...]:
        """The rows to translate: this glossary version, no text, fewer than MAX_TRIES attempts; oldest first."""
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(TranslationRow.id, TranslationRow.source, TranslationRow.attempts)
                    .where(
                        TranslationRow.language == lang,
                        TranslationRow.glossary_version == self._version,
                        TranslationRow.text.is_(None),
                        TranslationRow.attempts < MAX_TRIES,
                    )
                    .order_by(TranslationRow.id)
                )
            ).all()
        return tuple(Queued(r.id, r.source, r.attempts) for r in rows)

    async def store(self, lang: Language, english: str, text: str, model: str) -> None:
        """Put a translation on the row of the English text (the row is made first when missing)."""
        await self._queue(lang, [english])
        async with self._db.transaction() as session:
            await session.execute(
                update(TranslationRow)
                .where(
                    TranslationRow.language == lang,
                    TranslationRow.glossary_version == self._version,
                    TranslationRow.source_hash == source_hash(english),
                )
                .values(text=text, model=model, translated_at=self._clock.now())
            )

    async def _count_try(self, ids: Sequence[int], *, failed: bool = False) -> None:
        values = {"attempts": MAX_TRIES} if failed else {"attempts": TranslationRow.attempts + 1}
        async with self._db.transaction() as session:
            await session.execute(
                update(TranslationRow).where(TranslationRow.id.in_(list(ids))).values(**values)
            )

    async def _finish(self, row: Queued, text: str, model: str, *, tries: int) -> None:
        async with self._db.transaction() as session:
            await session.execute(
                update(TranslationRow)
                .where(TranslationRow.id == row.id)
                .values(
                    text=text,
                    model=model,
                    attempts=TranslationRow.attempts + tries,
                    translated_at=self._clock.now(),
                )
            )

    # -- the job ---------------------------------------------------------------------------------
    async def run_job(self) -> JobReport:
        """Send the queued texts in batches. With an empty queue it makes no call at all."""
        report = JobReport()
        for lang in Language:
            if lang is Language.en:
                continue
            rows = await self.queued(lang)
            for positions in batches([r.source for r in rows]):
                if not await self._translate_batch([rows[p] for p in positions], report):
                    return report
        return report

    async def _translate_batch(self, rows: list[Queued], report: JobReport) -> bool:
        """One batch, then each failing item once alone. False when an outage ends the run."""
        try:
            first = await self._call([r.source for r in rows], report)
        except AIError as error:
            return await self._outage(error, [r.id for r in rows], report)
        if first is None:  # the whole batch was rejected: one try for each of its texts
            await self._count_try([r.id for r in rows])
            return True
        model, texts = first
        for row, text in zip(
            rows, texts, strict=True
        ):  # store every paid-for item before any retry can stop the run
            if text is not None:
                await self._finish(row, text, model, tries=1)
                report.translated += 1
        for row, text in zip(rows, texts, strict=True):
            if text is not None:
                continue
            try:  # no try is counted before the call: an outage costs none, a timeout costs one (_outage)
                alone = await self._call([row.source], report)
            except AIError as error:
                return await self._outage(error, [row.id], report)
            if alone is not None and alone[1][0] is not None:
                await self._finish(
                    row, alone[1][0], alone[0], tries=1
                )  # the try of its batch answer
                report.translated += 1
            else:  # after its one retry alone a text is marked failed: it stays English
                await self._count_try([row.id], failed=True)
                report.failed += 1
        return True

    async def _outage(self, error: AIError, ids: list[int], report: JobReport) -> bool:
        """An outage ends the run and costs no try; a timeout costs one try for each text of the batch, so a
        batch too slow to answer cannot block the queue for ever."""
        if _timed_out(error):
            await self._count_try(ids)
        report.stopped = True
        return False

    async def _call(
        self, sources: Sequence[str], report: JobReport
    ) -> tuple[str, list[str | None]] | None:
        """One translate call. None: the whole batch is rejected. Else the served model and, for each
        source, its translation or None when that item failed its checks. An outage raises AIUnavailable
        (not a try); a request the API rejected is a rejected batch."""
        report.calls += 1
        try:
            result = await self._gateway.run(
                Route.translate, Parts(input_text=request_text(sources)), ctx=NO_CONTEXT
            )
        except AIRequestRejected:
            return None
        output = result.output
        if not result.ok or not isinstance(output, TranslateOutput):
            return None
        ids = [item.id for item in output.items]
        if sorted(ids) != list(range(1, len(sources) + 1)):  # missing, repeated or unknown id
            return None
        if any(not item.text.strip() for item in output.items):  # an empty text
            return None
        by_id = {item.id: item.text for item in output.items}
        texts: list[str | None] = []
        for position, source in enumerate(sources, start=1):
            candidate = by_id[position]
            texts.append(candidate if acceptable(source, candidate) else None)
        return str(result.served_model), texts
