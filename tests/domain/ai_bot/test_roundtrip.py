"""DTOs round-trip through JSON; the unions pick the right member back."""

from __future__ import annotations

import inspect
from datetime import date

import pytest
from pydantic import BaseModel, TypeAdapter

from plantnurse.domain import ai
from plantnurse.domain import bot_framework as bf
from plantnurse.domain.enums import CareKind, PlantStatus, SymptomKind
from plantnurse.domain.ids import PlantId, RoomId
from tests.domain.ai_bot._sample import sample


def _models(module: object) -> list[type[BaseModel]]:
    return [
        cls
        for _, cls in inspect.getmembers(module, inspect.isclass)
        if issubclass(cls, BaseModel) and cls.__module__ == module.__name__  # type: ignore[attr-defined]
    ]


def test_every_ai_model_round_trips() -> None:
    models = _models(ai)
    assert len(models) > 40
    for cls in models:
        m = sample(cls)
        assert cls.model_validate_json(m.model_dump_json()) == m, cls.__name__


def test_suggestion_payload_union_picks_each_member_back() -> None:
    payloads = [
        ai.PlantFactPayload(saucer=True),
        ai.CareEntryPayload(
            care_kind=next(iter(CareKind)), happened_on=date(2026, 3, 1), note=None
        ),
        ai.SymptomPayload(symptom=next(iter(SymptomKind)), note="curling"),
        ai.StatusPayload(status=PlantStatus.stressed, reason="wilting"),
    ]
    base = sample(ai.Suggestion)
    for payload in payloads:
        s = base.model_copy(update={"payload": payload})
        back = ai.Suggestion.model_validate_json(s.model_dump_json())
        assert back == s
        assert type(back.payload) is type(payload)


def test_event_and_outcome_unions_pick_each_member_back() -> None:
    events = TypeAdapter(ai.ChatEvent)
    for cls in (ai.TextDelta, ai.FallbackNotice, ai.TurnFinal, ai.TurnRefused, ai.TurnUnavailable):
        m = sample(cls)
        assert type(events.validate_json(events.dump_json(m))) is cls
    outcomes = TypeAdapter(ai.RouterOutcome)
    for out_cls in (ai.Resolved, ai.Pick, ai.Ask, ai.General):
        m = sample(out_cls)
        assert type(outcomes.validate_json(outcomes.dump_json(m))) is out_cls


def test_request_reply_union_and_result_unions_round_trip() -> None:
    for reply in (
        ai.MappedReply(kind="mapped", plant_id=PlantId(1)),
        ai.UnmappedReply(kind="unmapped", shown_plant_ids=(PlantId(2), PlantId(3))),
        None,
    ):
        req = sample(ai.RouteRequest).model_copy(update={"reply": reply})
        back = ai.RouteRequest.model_validate_json(req.model_dump_json())
        assert back == req
        assert type(back.reply) is type(reply)
    decision = TypeAdapter(ai.DecisionProposal | ai.AdvisorFailure)
    for cls in (ai.DecisionProposal, ai.AdvisorFailure):
        assert type(decision.validate_json(decision.dump_json(sample(cls)))) is cls


def test_every_bot_data_model_round_trips() -> None:
    samples: list[BaseModel] = [
        bf.Button(label="Water", callback_data="cgo:ch"),
        bf.Button(label="Later", intent=bf.ButtonIntent.unavailable, key="later", reason="Soon"),
        bf.Button(label="Open", web_app="https://example.org/app/"),
        bf.View(
            text="<b>x</b>",
            photo=bf.PhotoRef(file_id="abc"),
            rows=((bf.Button(label="a", url="https://example.org"),),),
        ),
        bf.BotCommandSpec(command="help", description="Help"),
        bf.PlantParams(plant_id=PlantId(5)),
        bf.PlantsListParams(scope=bf.PlantsFilter.room, room_id=RoomId(2), page=1),
        bf.ScreenRef(name="plant_card"),
        bf.HomeMenuEntry(key="today", label="Today", screen="today", order=10),
        bf.NoParams(),
    ]
    assert len(samples) >= 3
    for m in samples:
        assert type(m).model_validate_json(m.model_dump_json()) == m, type(m).__name__
    assert [c.command for c in bf.BOT_COMMANDS] == ["start", "home", "today", "add", "help"]


def test_every_params_model_is_a_screen_params() -> None:
    for cls in (
        bf.NoParams,
        bf.PlantParams,
        bf.PagedPlantParams,
        bf.RoomParams,
        bf.OccurrenceParams,
        bf.PlantsListParams,
        bf.IntakeQuestionParams,
        bf.CheckSoilParams,
        bf.SoilWalkParams,
        bf.TriageParams,
    ):
        assert issubclass(cls, bf.ScreenParams)
        assert cls.model_config.get("extra") == "forbid"
    with pytest.raises(ValueError, match="extra"):
        bf.PlantParams.model_validate({"plant_id": 1, "other": 2})
