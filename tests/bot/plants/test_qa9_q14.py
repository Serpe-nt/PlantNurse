"""QA9 Q14: a retried diagnosis card sends only the missing parts, a superseded card promises no follow-up,
an old episode's rescue plan is not shown for the new one, a second opinion with no diagnosis claims none and
tells the member when it was not delivered, and the intake watering line counts calendar days."""

from __future__ import annotations

from datetime import UTC, date, datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import SendMessage

from plantnurse.bot.plants import lazy
from plantnurse.bot.plants.callbacks import RescueCb
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.opinion import (
    PENDING,
    _remember,
    _unseen_opinion,
    opinion_blocks,
)
from plantnurse.bot.plants.triage import _from_earlier_episode, send_card
from plantnurse.bot.ui.out import SendResult, SendState
from plantnurse.domain.ai import DiagnosisResult, SecondOpinionResult
from plantnurse.domain.care_advisor import PlanView, RecoveryEpisode
from plantnurse.domain.enums import (
    IssueKey,
    Language,
    ObservationKind,
    PlanKind,
    PlantStatus,
    RescueState,
    SecondOpinionReason,
)
from plantnurse.domain.ids import HealthLogId, PlantId, ProtocolId
from plantnurse.domain.services import DiagnosisContent, FollowUpSpec
from tests.bot.plants.conftest import ADMIN, Harness, press
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import second_opinion_output

TODAY = date(2026, 12, 17)
PLANT = PlantId(7)


class _Out:
    """A recording send: `fail_at` is the 0-based call number that is refused (once)."""

    def __init__(self, fail_at: int | None = None) -> None:
        self.texts: list[str] = []
        self.rows: list[Any] = []
        self.calls = 0
        self.fail_at = fail_at

    async def send(self, chat_id: int, view: Any, **_: Any) -> SendResult:
        self.calls += 1
        if self.fail_at == self.calls - 1:
            self.fail_at = None
            return SendResult(state=SendState.failed, error="boom")
        self.texts.append(view.text)
        self.rows.append(view.rows)
        return SendResult(state=SendState.sent, message_id=self.calls)


class _MessageMap:
    async def record(self, *_: Any) -> None:
        return None


class _Engine:
    async def guarded_advice(self, plant_id: Any, *, lang: Language = Language.en) -> None:
        return None


class _Tasks:
    async def open_for_plant(self, plant_id: Any) -> tuple[()]:
        return ()


def _deps() -> Any:
    return SimpleNamespace(engine=_Engine(), message_map=_MessageMap(), tasks=_Tasks())


def _content(*, do_not: tuple[str, ...] = ()) -> DiagnosisContent:
    return DiagnosisContent(
        summary="Yellow leaves, most likely too much water.",
        causes=(),
        actions=(),
        do_not=do_not,
        issue_key=IssueKey.underwatering,
        pest_type=None,
        risks_noticed=(),
        suggested_status=None,
        follow_up=FollowUpSpec(
            due_in_days=3,
            observation=ObservationKind.same,
            what_to_look_for="Are the yellow leaves spreading?",
        ),
        staged_plan=None,
    )


def _result(
    *, content: DiagnosisContent, diagnosis_id: int | None, superseded: bool = False
) -> Any:
    return DiagnosisResult(
        kind="diagnosed",
        plant_id=PLANT,
        content=content,
        confidence=0.6,
        diagnosis_id=diagnosis_id,
        superseded=superseded,
        from_cache=False,
        served_model="claude-sonnet-5-5",
    )


def _plant() -> Any:
    return SimpleNamespace(id=PLANT, nickname="Fern", status=PlantStatus.healthy)


# --- B043: a retried card -------------------------------------------------------------------------


async def test_a_retried_card_sends_only_the_parts_that_did_not_arrive() -> None:
    long = _content(
        do_not=tuple(f"{n:02d} " + "x" * 400 for n in range(30))
    )  # well over 4,096 units
    result = _result(content=long, diagnosis_id=5)
    progress: dict[str, Any] = {}
    out = _Out(fail_at=1)  # part 1 arrives, part 2 is refused
    assert not await send_card(out, _deps(), 1, _plant(), result, TODAY, Language.en, progress)  # type: ignore[arg-type]
    first_try = list(out.texts)
    assert len(first_try) == 1 and progress == {"diagnosis": 5, "parts": 1}

    assert await send_card(out, _deps(), 1, _plant(), result, TODAY, Language.en, progress)  # type: ignore[arg-type]
    assert len(set(out.texts)) == len(out.texts), "a part reached the chat twice"
    assert out.texts[0] == first_try[0]
    assert out.rows[-1] and not any(out.rows[:-1])  # the buttons stay on the last part
    assert progress == {}


async def test_a_retry_for_another_diagnosis_starts_from_the_first_part() -> None:
    long = _content(do_not=tuple(f"{n:02d} " + "x" * 400 for n in range(30)))
    out = _Out()
    stale = {"diagnosis": 4, "parts": 2}
    assert await send_card(
        out,  # type: ignore[arg-type]
        _deps(),
        1,
        _plant(),
        _result(content=long, diagnosis_id=5),
        TODAY,
        Language.en,
        stale,
    )
    assert "Yellow leaves" in out.texts[0]  # a stale count of another diagnosis is not used


# --- B040: a superseded card ----------------------------------------------------------------------


async def test_a_superseded_card_promises_no_follow_up_and_says_it_was_not_saved() -> None:
    out = _Out()
    result = _result(content=_content(), diagnosis_id=None, superseded=True)
    assert await send_card(out, _deps(), 1, _plant(), result, TODAY, Language.en)  # type: ignore[arg-type]
    text = "\n".join(out.texts)
    assert "Check again on" not in text
    assert COPY.t(Language.en, "card.not_saved") in text
    assert not out.rows[-1]


async def test_a_recorded_card_keeps_its_follow_up_line() -> None:
    out = _Out()
    result = _result(content=_content(), diagnosis_id=5)
    await send_card(out, _deps(), 1, _plant(), result, TODAY, Language.en)  # type: ignore[arg-type]
    text = "\n".join(out.texts)
    assert "Check again on" in text and COPY.t(Language.en, "card.not_saved") not in text


# --- B042: the rescue plan of an episode that ended ----------------------------------------------------


def _episode(rescue: RescueState) -> RecoveryEpisode:
    at = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    return RecoveryEpisode(
        episode_id=ProtocolId(2),
        plant_id=PLANT,
        started_at=at,
        started_on=at.date(),
        hold_in_place_until=at.date(),
        rescue=rescue,
        rescue_plan_log_id=None,
        stall_clock_from=at,
        stall_due_on=at.date(),
        second_opinion_requested_at=None,
    )


def _view(kind: PlanKind, log_id: int | None) -> PlanView:
    return PlanView(
        plant_id=PLANT,
        plan_kind=kind,
        health_log_id=None if log_id is None else HealthLogId(log_id),
        diagnosis_id=None,
        starts_on=date(2026, 12, 1),
        steps=(),
        standing_instructions=None,
    )


def _health(*ids: int) -> Any:
    async def plans(plant_id: Any, *, since: Any = None, kinds: Any = None) -> tuple[Any, ...]:
        return tuple(SimpleNamespace(id=HealthLogId(i)) for i in ids)

    return SimpleNamespace(health=SimpleNamespace(plans=plans))


async def test_an_old_rescue_plan_is_not_this_episodes_plan_until_it_arrives() -> None:
    old = _view(PlanKind.rescue, 3)
    assert await _from_earlier_episode(_health(), old, _episode(RescueState.requested))
    assert await _from_earlier_episode(_health(), old, _episode(RescueState.unavailable))
    # the plan the episode received, a second opinion of this episode, and any plan with no episode
    assert not await _from_earlier_episode(_health(), old, _episode(RescueState.received))
    assert not await _from_earlier_episode(
        _health(3),
        old,
        _episode(RescueState.requested),
    )
    assert not await _from_earlier_episode(_health(), old, None)
    derived = _view(PlanKind.staged, None)
    assert not await _from_earlier_episode(_health(), derived, _episode(RescueState.requested))


async def test_the_rescue_button_says_being_prepared_not_the_old_plan(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    plant = PlantId(h.ids["fern"])

    async def current_plan(plant_id: PlantId, *, lang: Language = Language.en) -> PlanView:
        return _view(PlanKind.rescue, 9999).model_copy(update={"plant_id": plant_id})

    async def episode(plant_id: PlantId, *, lang: Language = Language.en) -> RecoveryEpisode:
        return _episode(RescueState.requested).model_copy(update={"plant_id": plant_id})

    h.world.advisor.current_plan = current_plan  # type: ignore[method-assign]
    h.world.advisor.recovery_episode = episode  # type: ignore[method-assign]
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, RescueCb(plant_id=plant).pack())
    assert COPY.t(Language.en, "tri.rescue_pending", name="Fern") == h.screen(ADMIN).text


# --- B041: the second opinion --------------------------------------------------------------------------


def _opinion(*, holds: bool) -> SecondOpinionResult:
    return SecondOpinionResult(
        kind="second_opinion",
        plant_id=PLANT,
        reason=SecondOpinionReason.admin_request,
        opinion=second_opinion_output(holds=holds).opinion,
        health_log_id=HealthLogId(7),
        superseded=False,
        from_cache=False,
        served_model="m",
    )


def test_a_second_opinion_with_no_diagnosis_does_not_say_the_first_one_holds() -> None:
    result = _opinion(holds=True)
    none = "\n".join(opinion_blocks("Fern", result, None, TODAY, had_diagnosis=False))
    assert COPY.t(Language.en, "so.holds") not in none
    assert COPY.t(Language.en, "so.no_diagnosis") in none
    some = "\n".join(opinion_blocks("Fern", result, None, TODAY, had_diagnosis=True))
    assert COPY.t(Language.en, "so.holds") in some
    uk = "\n".join(opinion_blocks("Fern", result, None, TODAY, Language.uk, had_diagnosis=False))
    assert COPY.t(Language.uk, "so.no_diagnosis") in uk


async def _open_opinion_button(h: Harness, key: str) -> None:
    plant = h.ids[key]
    h.session.text(ADMIN, "/start")
    await h.pump()
    await press(h, ADMIN, f"cgo:cc:{plant}")
    await h.tap_and_pump(ADMIN, "Not now")  # the first open asks a fact
    await press(h, ADMIN, f"cgo:cc:{plant}")


async def test_a_plant_with_no_diagnosis_gets_no_claim_about_one(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=True)))
    await _open_opinion_button(h, "fern")
    await h.tap_and_pump(ADMIN, "Second opinion")
    texts = [m.text for m in h.session.messages(ADMIN) if m.from_bot]
    assert not any(COPY.t(Language.en, "so.holds") in t for t in texts), texts
    assert any(COPY.t(Language.en, "so.no_diagnosis") in t for t in texts), texts


async def test_an_opinion_whose_send_times_out_tells_the_member(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=False)))
    await _open_opinion_button(h, "fern")
    h.session.script_timeout(SendMessage, chat_id=ADMIN)  # the opinion's own send gets no answer
    await h.tap_and_pump(ADMIN, "Second opinion")
    assert "did not confirm it arrived" in h.screen(ADMIN).text


async def test_asking_again_after_an_unconfirmed_send_shows_the_saved_opinion_for_free(
    plants_harness: Harness,
) -> None:
    h = plants_harness
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=False)))
    await _open_opinion_button(h, "fern")
    h.session.script_timeout(SendMessage, chat_id=ADMIN)  # the opinion's own send gets no answer
    await h.tap_and_pump(ADMIN, "Second opinion")
    assert "did not confirm it arrived" in h.screen(ADMIN).text
    paid = h.ai.arrange.api_calls("rescue_plan")
    assert paid == 1
    # nothing more is scripted: a second paid call would fail the test
    await h.tap_and_pump(ADMIN, "Second opinion")
    assert h.ai.arrange.api_calls("rescue_plan") == paid
    assert "did not confirm it arrived" not in h.screen(ADMIN).text
    shown = [m.text for m in h.session.messages(ADMIN) if m.from_bot and "second opinion" in m.text]
    assert shown, "the saved opinion was not shown again"


def _flow() -> FSMContext:
    return FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=1, chat_id=7, user_id=7))


def _entry(log_id: int) -> Any:
    opinion = second_opinion_output(holds=False).opinion
    return SimpleNamespace(id=HealthLogId(log_id), payload=opinion.model_dump(mode="json"))


async def test_a_note_for_a_saved_opinion_is_used_only_while_it_is_the_latest() -> None:
    plant = PlantId(3)
    state = _flow()
    await _remember(state, plant, HealthLogId(4), had_diagnosis=False)

    async def plans(plant_id: Any, **kw: Any) -> Any:
        return (_entry(4),)

    deps: Any = SimpleNamespace(health=SimpleNamespace(plans=plans))
    got = await _unseen_opinion(deps, state, plant)
    assert got is not None and got[1] is False and got[0].health_log_id == 4
    assert got[0].from_cache and not got[0].superseded

    async def newer(plant_id: Any, **kw: Any) -> Any:
        return (_entry(4), _entry(9))

    deps = SimpleNamespace(health=SimpleNamespace(plans=newer))
    assert (
        await _unseen_opinion(deps, state, plant) is None
    )  # a newer opinion exists: ask the model
    assert not (await state.get_data()).get(PENDING)  # and the note is gone


async def test_an_opinion_that_arrives_adds_no_delivery_notice(plants_harness: Harness) -> None:
    h = plants_harness
    h.ai.arrange.script("rescue_plan", ok(second_opinion_output(holds=False)))
    await _open_opinion_button(h, "fern")
    await h.tap_and_pump(ADMIN, "Second opinion")
    assert "did not confirm it arrived" not in h.screen(ADMIN).text
    assert any("second opinion" in m.text for m in h.session.messages(ADMIN) if m.from_bot)


# --- M031: calendar days in the household zone -------------------------------------------------------


class _Care:
    def __init__(self, happened_at: datetime) -> None:
        self._entry = SimpleNamespace(
            origin=SimpleNamespace(value="intake"), happened_at=happened_at, member_id=1
        )

    async def last_watering(self, plant_id: Any, *, include_intake: bool) -> Any:
        return self._entry


async def _line(
    monkeypatch: pytest.MonkeyPatch, happened: datetime, now: datetime, zone: str
) -> str:
    async def name(deps: Any, member_id: Any, lang: Any) -> str:
        return "Alex"

    async def time_zone() -> str:
        return zone

    monkeypatch.setattr(lazy, "member_name", name)
    ctx = SimpleNamespace(
        lang=Language.en,
        now=now,
        today=now.astimezone(ZoneInfo(zone)).date(),
        deps=SimpleNamespace(care=_Care(happened), household=SimpleNamespace(time_zone=time_zone)),
    )
    (line,) = await lazy.last_watering_line(ctx, SimpleNamespace(id=1))  # type: ignore[arg-type]
    return line


async def test_an_intake_watering_of_yesterday_evening_is_not_today(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    happened = datetime(2026, 12, 14, 21, 0, tzinfo=UTC)
    now = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    line = await _line(monkeypatch, happened, now, "UTC")
    assert "today" not in line and "about 1 day ago" in line


async def test_an_intake_watering_of_this_morning_is_today(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    happened = datetime(2026, 12, 15, 0, 5, tzinfo=UTC)
    now = datetime(2026, 12, 15, 23, 0, tzinfo=UTC)
    assert "today" in await _line(monkeypatch, happened, now, "UTC")


async def test_the_calendar_day_is_the_household_zones(monkeypatch: pytest.MonkeyPatch) -> None:
    # 22:30 UTC on the 14th is already the 15th in Kyiv (UTC+2): the same local day as 08:00 on the 15th
    happened = datetime(2026, 12, 14, 22, 30, tzinfo=UTC)
    now = datetime(2026, 12, 15, 6, 0, tzinfo=UTC)
    assert "today" in await _line(monkeypatch, happened, now, "Europe/Kyiv")
