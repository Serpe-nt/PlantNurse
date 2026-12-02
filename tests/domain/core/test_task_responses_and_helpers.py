"""TASK_RESPONSES equals care-rules.md section 8; guard_action; the small DTO methods."""

from __future__ import annotations

import re
from datetime import date

import pytest

from plantnurse.domain.engine import GuardedAdvice, guard_action
from plantnurse.domain.enums import (
    DecisionAction,
    ReadingMeaning,
    TaskKind,
    TaskResponse,
    TaskState,
)
from plantnurse.domain.services import TASK_RESPONSES, Occurrence, Reading
from tests.domain.core import _contracts as c
from tests.domain.core._sample import sample

TICKS = re.compile(r"`(\w+)`")


def _table() -> dict[TaskKind, tuple[TaskResponse, ...]]:
    section = c.text("care-rules.md").split("## 8.", 1)[1].split("## 9.", 1)[0]
    kinds = {k.value for k in TaskKind}
    responses = {r.value for r in TaskResponse}
    out: dict[TaskKind, tuple[TaskResponse, ...]] = {}
    for line in section.splitlines():
        cells = [x.strip() for x in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) < 3:
            continue
        row_kinds = [k for k in TICKS.findall(cells[0]) if k in kinds]
        if not row_kinds:
            continue
        seen: list[TaskResponse] = []
        for token in TICKS.findall(cells[1]):
            if token in responses and TaskResponse(token) not in seen:
                seen.append(TaskResponse(token))
        for kind in row_kinds:
            out[TaskKind(kind)] = tuple(seen)
    return out


def test_task_responses_equal_the_care_rules_table() -> None:
    table = _table()
    assert set(table) == set(TaskKind)
    assert set(TASK_RESPONSES) == set(TaskKind)
    for kind in TaskKind:
        assert TASK_RESPONSES[kind] == table[kind], kind


def test_task_responses_are_read_only() -> None:
    with pytest.raises(TypeError):
        TASK_RESPONSES[TaskKind.water] = ()  # type: ignore[index]


@pytest.mark.parametrize("proposed", list(DecisionAction))
@pytest.mark.parametrize("current", list(DecisionAction))
def test_guard_action(proposed: DecisionAction, current: DecisionAction) -> None:
    advice = sample(GuardedAdvice).model_copy(update={"action": current})
    expected = (
        current
        if proposed is DecisionAction.water and current is not DecisionAction.water
        else proposed
    )
    assert guard_action(proposed, advice) is expected


def test_extra_task_accepts_only_chores() -> None:
    from pydantic import ValidationError

    from plantnurse.domain.engine import ExtraTask

    ExtraTask(kind=TaskKind.rotate, due_in_days=1, note="x")
    with pytest.raises(ValidationError):
        ExtraTask(kind=TaskKind.water, due_in_days=1, note="x")


def test_reading_ready_follows_the_meaning() -> None:
    r = sample(Reading)
    assert r.model_copy(update={"meaning": ReadingMeaning.ready}).ready is True
    assert r.model_copy(update={"meaning": ReadingMeaning.veto}).ready is False


def test_occurrence_window_helpers() -> None:
    o = sample(Occurrence).model_copy(
        update={
            "state": TaskState.open,
            "earliest_on": date(2026, 3, 10),
            "latest_on": date(2026, 3, 12),
        }
    )
    assert o.includes(date(2026, 3, 10)) and o.includes(date(2026, 3, 12))
    assert not o.includes(date(2026, 3, 9)) and not o.includes(date(2026, 3, 13))
    assert not o.is_must_do(date(2026, 3, 11))
    assert o.is_must_do(date(2026, 3, 12))
    assert o.model_copy(update={"state": TaskState.snoozed}).is_must_do(date(2026, 3, 13))
    assert not o.model_copy(update={"state": TaskState.done}).is_must_do(date(2026, 3, 13))
