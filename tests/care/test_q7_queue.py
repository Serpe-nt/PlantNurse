"""Q7: care queues a task payload's English text for translation when it creates the task (i18n.md 5 rule 5)."""

from __future__ import annotations

from datetime import date

from plantnurse.care.handlers import Handlers
from plantnurse.domain.enums import Language, TaskKind
from plantnurse.domain.services import Users
from tests.care.conftest import CareWorld
from tests.care.stubs import LightScript

SEASONAL = "From April this spot gets strong direct sun; consider moving it back."


async def seasonal_task(w: CareWorld) -> str:
    w.set_today(date(2027, 3, 15))
    pid = await w.plant()
    w.light.scripts[pid] = LightScript(dli=4.0, spring_scorch=frozenset({4}))
    await Handlers(w.advisor).job_daily(w.clock.now())
    (task,) = await w.kinds(pid, TaskKind.seasonal_advice)
    return str((task.payload or {})["text"])


async def test_a_ukrainian_member_gets_the_payload_text_queued(world: CareWorld) -> None:
    w = world
    await w.container.get(Users).set_language(w.helper, Language.uk)
    text = await seasonal_task(w)
    assert text == SEASONAL
    assert w.translations.queued == [(Language.uk, SEASONAL)]


async def test_an_english_only_household_makes_no_request(world: CareWorld) -> None:
    w = world
    await seasonal_task(w)
    assert w.translations.queued == []


async def test_switching_to_ukrainian_queues_the_texts_of_open_tasks(world: CareWorld) -> None:
    w = world
    text = await seasonal_task(w)  # made while every member reads English
    assert w.translations.queued == []
    users = w.container.get(Users)
    await users.set_language(w.helper, Language.en)  # no change of language: nothing
    await w.drain()
    assert w.translations.queued == []
    await users.set_language(w.helper, Language.uk)
    await w.drain()
    assert w.translations.queued == [(Language.uk, text)]
    await users.set_language(w.helper, Language.uk)  # a repeat is harmless
    await w.drain()
    assert w.translations.queued == [(Language.uk, text)]
    w.translations.queued.clear()
    await users.set_language(w.helper, Language.en)  # back to English: nothing
    await w.drain()
    assert w.translations.queued == []
