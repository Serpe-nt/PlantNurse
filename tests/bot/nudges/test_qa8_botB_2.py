"""QA8 batch 2: done soil walk, refill line on a reservoir check, alert subject case, 429 is uncertain."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.render import Unit, walk_shown
from plantnurse.bot.nudges.sink import BotNudgeSink
from plantnurse.bot.ui.out import SendResult, SendState
from plantnurse.domain.enums import (
    Language,
    NudgeKind,
    TaskKind,
    TaskState,
)
from plantnurse.domain.nudges import DeliveryUncertain, SoilWalkLink
from tests.bot.nudges.conftest import HELPER, Runner


class _Ctx:
    def __init__(self, lang: Language, states: list[TaskState]) -> None:
        self.lang = lang
        self.rooms = {1: "Kitchen"}
        self._occ = {i: SimpleNamespace(state=s) for i, s in enumerate(states, 1)}

    async def occ(self, occurrence_id: int) -> SimpleNamespace:
        return self._occ[occurrence_id]


@pytest.mark.parametrize("lang", [Language.en, Language.uk])
async def test_a_finished_soil_walk_reads_as_done_not_zero_plants(lang: Language) -> None:
    link = SoilWalkLink(room_id=1, occurrence_ids=(1, 2), plant_ids=(1, 2))
    shown = await walk_shown(
        _Ctx(lang, [TaskState.done, TaskState.done]),  # type: ignore[arg-type]
        Unit("walk", 1, link=link),  # type: ignore[arg-type]
    )
    assert shown is not None and not shown.is_open
    assert shown.lines == [COPY.t(lang, "walk.done", room="Kitchen", total=2)]
    assert " 0 " not in shown.lines[0]


async def test_a_reservoir_check_offers_a_refill_not_a_watering(runner: Runner) -> None:
    await runner.sheet("pothos_reservoir", TaskKind.reservoir_check)
    await runner.tap(HELPER, "Low")
    text = runner.text(HELPER)
    assert COPY.t(Language.en, "sheet.refill_due") in text
    assert "watering" not in text
    assert "💧 Refilled" in runner.labels(HELPER)


def test_alert_subject_reads_in_the_middle_of_a_sentence() -> None:
    en = COPY.t(
        Language.en, "alert.heat", t="35", when="noon", subject=COPY.t(Language.en, "alert.subject")
    )
    assert en.endswith("for a plant.")
    limit = COPY.t(Language.en, "alert.frost_limit", subject="a plant", t="2")
    assert limit == "The limit for a plant is 2 °C."


class _Out:
    async def send(self, chat_id, view, *, retry_after=True, silent=False):  # type: ignore[no-untyped-def]
        return SendResult(state=SendState.failed, error="retry_after")


class _Users:
    async def member(self, member_id):  # type: ignore[no-untyped-def]
        return SimpleNamespace(telegram_user_id=1)


class _Sink(BotNudgeSink):
    async def _views(self, nudge, delivery, chat_id):  # type: ignore[no-untyped-def]
        async def render():  # type: ignore[no-untyped-def]
            return SimpleNamespace()

        return [(1, (), render)]


def test_a_rate_limited_page_is_uncertain_so_it_is_retried() -> None:
    rt = SimpleNamespace(deps=SimpleNamespace(users=_Users(), settings=None), out=_Out())
    nudge = SimpleNamespace(kind=NudgeKind.urgent_alert, content=None, plant_id=None, id=1)
    outcome = asyncio.run(_Sink(rt).deliver(nudge, SimpleNamespace(member_id=1, pages=())))  # type: ignore[arg-type]
    assert isinstance(outcome, DeliveryUncertain)
