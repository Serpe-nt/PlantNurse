"""QA7 lang_translate_job_*: an outage on the retry alone costs no try, a timeout costs exactly one
(i18n.md 5 rule 3; ai-routes.md 12, ai.translate)."""

from __future__ import annotations

from sqlalchemy import select

from plantnurse.ai.translations import SqlTranslations
from plantnurse.container import Database
from plantnurse.db.models.ai import TranslationRow
from tests.ai.translate.conftest import UK, answer
from tests.fakes.claude_client import FakeClaudeClient, timeout, unavailable

WATER = "Water it today."
MIST = "Mist the <b>leaves</b> twice (about 2.5 ml)."
GOOD_WATER = "Полийте сьогодні."
BAD_MIST = "Обприскайте двічі (приблизно 2,5 мл)."  # tags dropped: fails the per-item check


async def attempts_of(db: Database, source: str) -> int:
    async with db.session() as session:
        row = (
            await session.execute(select(TranslationRow).where(TranslationRow.source == source))
        ).scalar_one()
        return row.attempts


async def test_three_outages_on_the_retry_alone_do_not_retire_the_text(
    translations: SqlTranslations, fake: FakeClaudeClient, db: Database
) -> None:
    await translations.request(UK, [WATER, MIST])
    fake.script("translate", answer(GOOD_WATER, BAD_MIST))
    fake.script("translate", unavailable())
    assert (await translations.run_job()).stopped
    for _ in range(2):
        fake.script("translate", answer(BAD_MIST))
        fake.script("translate", unavailable())
        assert (await translations.run_job()).stopped
    assert await attempts_of(db, MIST) == 0
    assert [q.source for q in await translations.queued(UK)] == [MIST]


async def test_a_timeout_on_the_retry_alone_costs_one_try_not_two(
    translations: SqlTranslations, fake: FakeClaudeClient, db: Database
) -> None:
    await translations.request(UK, [WATER, MIST])
    fake.script("translate", answer(GOOD_WATER, BAD_MIST))
    fake.script("translate", timeout())
    await translations.run_job()
    assert await attempts_of(db, MIST) == 1
