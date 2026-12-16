"""Registers the translations (i18n.md section 5): the store the other packages read through
`Translations`, the job `ai.translate` and the eager queue.

Services register after ai, so the household's members are looked up when a result arrives, not here.
"""

from __future__ import annotations

from datetime import datetime

from plantnurse.ai.gateway import Gateway, RouteResult
from plantnurse.ai.translatable import texts_of
from plantnurse.ai.translations import JOB_SECONDS, SqlTranslations
from plantnurse.container import Container, Interval
from plantnurse.domain.ai import Translations
from plantnurse.domain.enums import Language
from plantnurse.domain.services import Users


def register(container: Container) -> None:
    translations = SqlTranslations(
        db=container.db, gateway=container.get(Gateway), clock=container.clock
    )
    container.provide(Translations, translations)

    async def run_job(_now: datetime) -> None:
        await translations.run_job()

    container.jobs.add("ai.translate", Interval(JOB_SECONDS), (), run_job)

    async def queue_at_once(result: RouteResult) -> None:
        """A model-written text the ai package returns is queued for every language the household reads
        (an English-only household queues nothing)."""
        texts = texts_of(result.output)
        if not texts or not container.has(Users):
            return
        members = await container.get(Users).members()
        for lang in {m.language for m in members} - {Language.en}:
            await translations.request(lang, texts)

    container.get(Gateway).add_result_observer(queue_at_once)
