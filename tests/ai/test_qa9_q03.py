"""QA round 9, batch Q03 (ai): the species retry sweep past a rejected key, a blank decision question, summary
dates across local midnight, the open diagnosis outside the second-opinion window, the assumed-pot range label,
and a late result for a purged plant."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import delete, select

from plantnurse.ai.analyses import Analyses, AnalysisKey
from plantnurse.ai.conversations import Conv, Msg
from plantnurse.ai.guard_context import pot_is_assumed, render_advice
from plantnurse.ai.late import Late
from plantnurse.ai.rescue import RescuePlanner
from plantnurse.ai.schemas import decisions
from plantnurse.ai.summarise import Summariser
from plantnurse.app import build_app
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.models.ai import AnalysisRow
from plantnurse.db.models.services import PlantRow
from plantnurse.domain.ai import DecisionOutput, SpeciesKnowledge
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import (
    ChatRole,
    Compass8,
    DecisionAction,
    Effort,
    FeedAdvice,
    IssueKey,
    ObstructionPreset,
    PotSize,
    Route,
    SecondOpinionReason,
    WindowSizePreset,
)
from plantnurse.domain.ids import (
    ChatMessageId,
    ConversationId,
    DiagnosisId,
    MemberId,
    PlantId,
    SpeciesKey,
)
from plantnurse.domain.services import Inventory, NewPlant
from tests.ai.conftest import seed_plants
from tests.fakes.claude_client import FakeClaudeClient, ok, rejected
from tests.fakes.factories_edges import species_output
from tests.fakes.plugin_core import FakeWorld


# -- M015.upgrade.1: a rejected key does not starve the later keys of the retry sweep -------------------
async def test_a_rejected_species_key_does_not_starve_the_later_keys(
    migrated_db: Settings, manual_clock: ManualClock, fake_services: FakeWorld
) -> None:
    fake = FakeClaudeClient()
    app = build_app(migrated_db, manual_clock, None, fake, packages=["plantnurse.ai"])
    container = app.container
    try:
        services = fake_services.services
        container.provide(Inventory, services.inventory)
        admin = await fake_services.admin()
        room = (
            await services.inventory.quick_room(
                admin,
                "Den",
                Compass8.s,
                window=WindowSizePreset.medium,
                obstruction=ObstructionPreset.open_sky,
            )
        ).id
        for key in ("aloe vera", "hoya carnosa"):  # sorted order: aloe first
            await services.inventory.create_plant(
                admin, NewPlant(room_id=room, species_key=SpeciesKey(key))
            )
        species = container.get(SpeciesKnowledge)
        job = container.jobs.get("ai.retry_profiles").fn
        now = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
        fake.script("species_profile", rejected(400), repeat=True, match=lambda b: "Aloe" in str(b))
        fake.script("species_profile", ok(species_output()), repeat=True)
        await job(now)
        assert await species.get(SpeciesKey("hoya carnosa")) is not None
        assert (
            await species.get(SpeciesKey("aloe vera")) is None
        )  # still retried each hour, never stored
    finally:
        await container.db.close()


# -- M014.limits.1: a blank decision question is no question --------------------------------------------
def _decision(**overrides: object) -> DecisionOutput:
    base: dict[str, object] = {
        "action": "water", "due_in_days": 0, "urgency": "soon", "amount_ml": None,
        "technique_hint": None, "reason": "The top of the soil is dry.", "confidence": 0.8,
        "review_in_days": 3, "extra_tasks": (), "status_suggestion": None, "question": None,
    }  # fmt: skip
    base.update(overrides)
    return DecisionOutput.model_construct(**base)  # type: ignore[arg-type]


def test_a_whitespace_only_question_becomes_none_and_a_real_one_is_kept() -> None:
    run = decisions.clamp_decision()
    blank, _ = run(_decision(question="   \n  "))
    assert isinstance(blank, DecisionOutput) and blank.question is None
    kept, clamped = run(_decision(question="Is the pot draining?"))
    assert isinstance(kept, DecisionOutput)
    assert kept.question == "Is the pot draining?" and "question" not in clamped


# -- B050.calendar.1: summary input dates each turn by its own local day ----------------------------------
class _Messages:
    def __init__(self, rows: list[Msg]) -> None:
        self._rows = rows

    async def messages(self, conversation_id: Any, session_ids: list[str]) -> list[Msg]:
        return [m for m in self._rows if m.session_id in session_ids]


class _Gateway:
    def __init__(self) -> None:
        self.parts: Any = None

    async def run(self, route: Any, parts: Any, *, postprocess: Any, ctx: Any) -> Any:
        self.parts = parts
        return SimpleNamespace(ok=False, output=None)


def _msg(n: int, role: ChatRole, text: str, at: datetime, session: str = "sess-1") -> Msg:
    return Msg(
        id=ChatMessageId(n), conversation_id=ConversationId(1), session_id=session, role=role,
        text=text, image_refs=[], served_model=None, refused=False, replay=True, created_at=at,
    )  # fmt: skip


async def test_a_session_across_local_midnight_dates_each_turn_by_its_own_day() -> None:
    # Europe/Kyiv is UTC+2 in December: 21:55 UTC on 16 Dec is 23:55 local, 22:10 UTC is 00:10 on 17 Dec
    rows = [
        _msg(1, ChatRole.user, "I watered the fern yesterday", datetime(2026, 12, 16, 21, 55, tzinfo=UTC)),
        _msg(2, ChatRole.assistant, "Noted.", datetime(2026, 12, 16, 21, 56, tzinfo=UTC)),
        _msg(3, ChatRole.user, "Any other tips?", datetime(2026, 12, 16, 22, 10, tzinfo=UTC)),
    ]  # fmt: skip

    async def tz() -> str:
        return "Europe/Kyiv"

    gateway = _Gateway()
    summariser = Summariser(
        conversations=_Messages(rows),  # type: ignore[arg-type]
        gateway=gateway,  # type: ignore[arg-type]
        ports=SimpleNamespace(household=SimpleNamespace(time_zone=tz)),  # type: ignore[arg-type]
        clock=None,  # type: ignore[arg-type]
    )
    conv = Conv(
        id=ConversationId(1), member_id=MemberId(2), plant_id=None, rolling_summary=None,
        summary_updated_at=None, session_id="sess-1", state={},
        last_activity_at=datetime(2026, 12, 16, 22, 15, tzinfo=UTC),
        created_at=datetime(2026, 12, 16, 21, 50, tzinfo=UTC),
    )  # fmt: skip
    await summariser.fold(conv, ["sess-1"])
    text: str = gateway.parts.input_text
    lines = text.splitlines()
    assert lines[1] == "SESSION DATE: 2026-12-16"
    assert text.index("SESSION DATE: 2026-12-16") < text.index("I watered the fern yesterday")
    assert (
        text.index("Noted.")
        < text.index("SESSION DATE: 2026-12-17")
        < text.index("Any other tips?")
    )


# -- B041.longhaul.1: the open diagnosis and open symptoms are never cut by the window --------------------
async def _async(value: Any) -> Any:
    return value


class _Empty:
    async def status_history(self, *_: Any, **__: Any) -> tuple[()]:
        return ()

    async def plans(self, *_: Any, **__: Any) -> tuple[()]:
        return ()

    async def photo_comparisons(self, *_: Any, **__: Any) -> tuple[()]:
        return ()

    async def readings(self, *_: Any, **__: Any) -> tuple[()]:
        return ()

    async def entries(self, *_: Any, **__: Any) -> tuple[()]:
        return ()

    async def latest_plan(self, *_: Any, **__: Any) -> None:
        return None


async def test_an_old_open_diagnosis_and_symptom_reach_the_second_opinion() -> None:
    now = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)
    content = SimpleNamespace(
        issue_key=IssueKey.overwatering_or_root_rot, summary="Roots look waterlogged.",
        causes=(), actions=(), follow_up=None,
    )  # fmt: skip

    def diagnosis(n: int, days: int, closed: bool) -> SimpleNamespace:
        return SimpleNamespace(
            id=DiagnosisId(n), recorded_at=now - timedelta(days=days), superseded_by=None,
            closed_at=now if closed else None, content=content,
        )  # fmt: skip

    def symptom(n: int, days: int, closed: bool) -> SimpleNamespace:
        return SimpleNamespace(
            id=n, observed_at=now - timedelta(days=days), note=None,
            closed_at=now if closed else None, kind=SimpleNamespace(value=f"kind{n}"),
        )  # fmt: skip

    old_open, old_closed = diagnosis(1, 40, False), diagnosis(2, 50, True)
    sy_old_open, sy_old_closed = symptom(1, 40, False), symptom(2, 41, True)

    class Health(_Empty):
        async def diagnoses(self, *_: Any, **__: Any) -> tuple[Any, ...]:
            return (old_open, old_closed)

        async def symptoms(
            self, plant_id: Any, *, since: Any = None, include_closed: bool = False
        ) -> tuple[Any, ...]:
            rows = [sy_old_open, sy_old_closed]
            return tuple(
                r for r in rows
                if (include_closed or r.closed_at is None) and (since is None or r.observed_at >= since)
            )  # fmt: skip

    ports = SimpleNamespace(
        household=SimpleNamespace(time_zone=lambda: _async("UTC")), health=Health(), care=_Empty()
    )
    planner = RescuePlanner.__new__(RescuePlanner)
    planner._ports = ports  # type: ignore[assignment]
    text = await planner._history(
        SimpleNamespace(id=PlantId(1)),  # type: ignore[arg-type]
        SecondOpinionReason.admin_request,
        now - timedelta(days=28),
    )
    diagnoses = text.split("Diagnoses:", 1)[1].split("\nPlans:", 1)[0]
    assert "(open)" in diagnoses and "(closed)" not in diagnoses  # closed history stays windowed
    symptoms = text.split("Symptoms:", 1)[1].split("\nReadings:", 1)[0]
    assert "kind1 (open)" in symptoms and "kind2" not in symptoms


# -- B045.firstweek.1: a range from an assumed pot is labelled as an estimate -----------------------------
def _advice(**over: Any) -> GuardedAdvice:
    base: dict[str, Any] = {
        "action": DecisionAction.water, "next_on": date(2026, 12, 18), "amount_ml": None,
        "amount_range_ml": (400, 650), "technique": "About 400-650 ml (estimate)", "check_kind": None,
        "feed": FeedAdvice.held, "holds": (), "evidence": (), "estimates": (), "alerts": (),
    }  # fmt: skip
    base.update(over)
    return GuardedAdvice.model_construct(**base)


def test_the_assumed_pot_range_line_says_it_is_an_estimate() -> None:
    assumed = next(
        x for x in render_advice(_advice(), range_is_estimate=True) if "Amount range" in x
    )
    known = next(x for x in render_advice(_advice()) if "Amount range" in x)
    assert "400 to 650 ml (estimate" in assumed
    assert known == "Amount range for this pot: 400 to 650 ml"


def test_a_pot_is_assumed_only_without_a_diameter_and_a_size() -> None:
    assert pot_is_assumed(PotSize.unknown, None)
    assert not pot_is_assumed(PotSize.medium, None)
    assert not pot_is_assumed(PotSize.unknown, 18.0)


# -- B074.outage.1: a late result for a purged plant is dropped, not raised ----------------------------
async def test_a_late_result_for_a_purged_plant_is_dropped_without_raising(
    db: Database,
    manual_clock: ManualClock,
) -> None:
    (plant,) = await seed_plants(db, ["Basil"])
    late = Late(Analyses(db, manual_clock))
    key = AnalysisKey(
        route=Route.photo_compare, model="claude-sonnet-5-5", effort=Effort.low,
        prompt_shared="shared_v1", prompt_route="compare_v1", schema_hash="schema",
        image_hashes=("hash-earlier", "hash-later"),
    )  # fmt: skip
    async with db.transaction() as session:
        await session.execute(delete(PlantRow).where(PlantRow.id == int(plant)))
    stored = await late.store(
        key, {"outcome": "same", "evidence": "no change"}, served_model="claude-sonnet-5-5",
        fallback_served=False, plant_id=plant, plant_revision=1, applicable=False,
    )  # fmt: skip
    assert stored.analysis_id is None and stored.applicable is False
    async with db.session() as session:
        rows = (await session.execute(select(AnalysisRow.id))).scalars().all()
    assert list(rows) == []
