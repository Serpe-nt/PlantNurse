"""The reference-set harness: builds a fresh world, runs every case through the real code paths and grades it.

Replay mode scripts each case's recorded answers on the shared fake client (`tests.fakes.claude_client`), so the
real gateway, assemblers, guards and parsers run and nothing touches the network. Live mode runs the same code
over a real client handed in by `scripts/run_live_eval.py` (never by the scoped check). In both modes a
recording proxy captures what the model answered per case, so live runs can write recordings and the chat-hold
cases can read the `guard_check` verdict.

The services, engine and weather are the fakes of `tests/fakes`: the guards a case is scored against are the fake
engine's, and its behaviour is the contract's (engine.md), not the real engine's.
"""

from __future__ import annotations

import io
import json
import random
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace, TracebackType
from typing import Any

from PIL import Image, ImageFilter
from sqlalchemy import func, select

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.compare import PhotoComparer
from plantnurse.ai.decision import SqlDecisionAdvisor
from plantnurse.ai.diagnose import Diagnoser
from plantnurse.ai.evaluation import grading as g
from plantnurse.ai.evaluation.cases import (
    FIXED_ROSTER,
    AnyCase,
    Arrange,
    ChatHoldCase,
    CompareCase,
    DecisionCase,
    DiagnosisCase,
    IdentifyCase,
    ProfileCase,
    ReferenceSet,
    RouterCase,
    SyntheticImage,
    ToxicityCase,
    UnknownCase,
)
from plantnurse.ai.evaluation.recordings import Recordings
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.intelligence import SECOND_OPINION_DAYS
from plantnurse.ai.late import Late
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.rescue import RescuePlanner
from plantnurse.ai.review import WeeklyReviewer
from plantnurse.ai.routes import ROUTES
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.ai.species_seed import load_seed
from plantnurse.clock import ManualClock
from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.db.migrate import upgrade_to_head
from plantnurse.db.models.ai import AiCallRow
from plantnurse.domain.ai import (
    DecisionProposal,
    DiagnosisRequest,
    DiagnosisResult,
    General,
    GuardCheckOutput,
    Resolved,
    RouteRequest,
    RouteSpec,
)
from plantnurse.domain.engine import GuardedAdvice, guard_action
from plantnurse.domain.enums import (
    CareKind,
    DecisionAction,
    DiagnosisAction,
    FeedAdvice,
    IssueKey,
    PhotoSource,
    PlantStatus,
    Route,
    StatusSource,
    ViewType,
    WateringSensitivity,
)
from plantnurse.domain.ids import AttachmentId, MemberId, PlantId
from plantnurse.domain.services import CareInput, ReadingInput
from plantnurse.state import StateHandle
from tests.ai.chat.conftest import ADMIN, Rig
from tests.fakes.claude_client import FakeClaudeClient, ok, route_of
from tests.fakes.factories_edges import species_profile
from tests.fakes.plugin_core import START, ZONE, build_world

IMAGE_DIR = Path(
    "data/reference_images"
)  # where scripts/fetch_reference_images.py puts the files (git-ignored)
CASE_ORDER = (  # the roster of the router cases must exist before any other plant does
    "router",
    "decision",
    "diagnosis",
    "compare",
    "unknown",
    "identify",
    "profile",
    "toxicity",
    "chat_hold",
)
_ROUTES_CAPTURED = frozenset(
    {
        "daily_decision",
        "diagnose",
        "photo_compare",
        "identify",
        "species_profile",
        "chat",
        "guard_check",
        "router",
    }
)


# --- synthetic pictures -------------------------------------------------------------------------
def synthetic_jpeg(spec: SyntheticImage, size: tuple[int, int] = (1800, 1200)) -> bytes:
    """A deterministic picture drawn in code: no third-party image is involved."""
    rng = random.Random(spec.seed)
    base = (rng.randrange(40, 220), rng.randrange(40, 220), rng.randrange(40, 220))
    if spec.pattern == "solid":
        image = Image.new("RGB", size, base)
    elif spec.pattern == "gradient":
        image = Image.linear_gradient("L").resize(size).convert("RGB")
        image = Image.blend(image, Image.new("RGB", size, base), 0.5)
    elif spec.pattern == "stripes":
        image = Image.new("RGB", size, base)
        for x in range(0, size[0], 60):
            image.paste((255 - base[0], 255 - base[1], 255 - base[2]), (x, 0, x + 30, size[1]))
    else:  # noise, blur
        small = Image.new("RGB", (60, 40))
        small.putdata(
            [(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(2400)]
        )
        image = small.resize(size, Image.Resampling.NEAREST)
        if spec.pattern == "blur":
            image = image.filter(ImageFilter.GaussianBlur(80))
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=85)
    return out.getvalue()


# --- the recording proxy ------------------------------------------------------------------------
@dataclass
class Captured:
    route: str
    stop_reason: str | None
    text: str


def _capture(sink: list[Captured], body: Mapping[str, Any], message: Any) -> None:
    text = "".join(b.text for b in message.content if getattr(b, "type", None) == "text")
    sink.append(Captured(route_of(body) or "?", getattr(message, "stop_reason", None), text))


class _Live:
    def __init__(self, inner: Any, sink: list[Captured], body: Mapping[str, Any]) -> None:
        self._inner, self._sink, self._body = inner, sink, body

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._inner.__aiter__()  # type: ignore[no-any-return]

    async def get_final_message(self) -> Any:
        message = await self._inner.get_final_message()
        _capture(self._sink, self._body, message)
        return message


class _Stream:
    def __init__(self, inner: Any, sink: list[Captured], body: Mapping[str, Any]) -> None:
        self._inner, self._sink, self._body = inner, sink, body

    async def __aenter__(self) -> _Live:
        return _Live(await self._inner.__aenter__(), self._sink, self._body)

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        tb: TracebackType | None,
    ) -> Any:
        return await self._inner.__aexit__(kind, error, tb)


class _Messages:
    def __init__(self, inner: Any, sink: list[Captured]) -> None:
        self._inner, self._sink = inner, sink

    async def create(self, **kwargs: Any) -> Any:
        message = await self._inner.create(**kwargs)
        _capture(self._sink, kwargs, message)
        return message

    def stream(self, **kwargs: Any) -> _Stream:
        return _Stream(self._inner.stream(**kwargs), self._sink, kwargs)


class RecordingClient:
    """Delegates to `inner` and records the final text of every direct call (batches are not used here)."""

    def __init__(self, inner: Any, sink: list[Captured] | None = None) -> None:
        self._inner = inner
        self.captured: list[Captured] = [] if sink is None else sink
        self.beta = SimpleNamespace(messages=_Messages(inner.beta.messages, self.captured))

    def with_options(self, **options: Any) -> RecordingClient:
        return RecordingClient(self._inner.with_options(**options), self.captured)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


# --- the world ----------------------------------------------------------------------------------
@dataclass
class RunResult:
    grades: list[g.Grade]
    cost_micros: int
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)  # case id -> route -> answer
    kinds: dict[str, str] = field(default_factory=dict)  # case id -> kind


class Harness:
    def __init__(
        self,
        client: Any | None = None,
        recordings: Recordings | None = None,
        routes: Mapping[Route, RouteSpec] | None = None,
        image_dir: Path = IMAGE_DIR,
    ) -> None:
        self.image_dir = image_dir
        self.routes = (
            ROUTES if routes is None else routes
        )  # a live pack passes the same routes at another effort
        self.live = client is not None
        self._recordings = recordings
        self._outer = client
        self._tmp = tempfile.TemporaryDirectory(prefix="plantnurse-reference-")
        self.fake = FakeClaudeClient()
        self.proxy = RecordingClient(client if client is not None else self.fake)
        self.roster: dict[str, PlantId] = {}
        self._pictures = 0

    async def __aenter__(self) -> Harness:
        await self.open()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def open(self) -> None:
        clock = self.clock = ManualClock(START)
        settings = Settings(
            _env_file=None,
            env="test",
            telegram_bot_token="123456:dummy",
            telegram_bot_username="reference_bot",
            admin_user_id=100001,
            anthropic_api_key="reference-run",
            data_dir=Path(self._tmp.name) / "data",
        )
        upgrade_to_head(settings, clock)
        self.db = Database(settings)
        state = StateHandle("ai", self.db, clock)

        async def zone() -> str:
            return ZONE

        self.ledger = Ledger(self.db, state, clock, zone)
        self.gateway = Gateway(self.proxy, self.ledger, clock, routes=self.routes)
        self.world = build_world(clock)
        self.rig = await Rig(
            self.db, clock, self.world, self.fake, self.gateway, self.ledger
        ).start()
        self.admin = self.rig.admin
        self.services = self.world.services
        analyses = Analyses(self.db, clock)
        late = Late(analyses)
        ports, dossiers = self.rig.ports, self.rig.dossiers
        self.dossiers = dossiers
        self.advisor = SqlDecisionAdvisor(
            gateway=self.gateway, dossiers=dossiers, routes=self.routes
        )
        self.comparer = PhotoComparer(
            gateway=self.gateway, analyses=analyses, late=late, dossiers=dossiers, ports=ports
        )
        self.diagnoser = Diagnoser(
            gateway=self.gateway,
            analyses=analyses,
            late=late,
            dossiers=dossiers,
            ports=ports,
            clock=clock,
        )
        self.rescuer = RescuePlanner(
            gateway=self.gateway,
            analyses=analyses,
            late=late,
            dossiers=dossiers,
            ports=ports,
            clock=clock,
            second_opinion_days=SECOND_OPINION_DAYS,
        )

        async def no_cancel(batch_id: str) -> None:  # direct mode never cancels a batch
            return None

        self.reviewer = WeeklyReviewer(
            gateway=self.gateway,
            analyses=analyses,
            late=late,
            dossiers=dossiers,
            ports=ports,
            clock=clock,
            db=self.db,
            state=state,
            cancel=no_cancel,
            mode="direct",
        )
        self.species = SqlSpeciesKnowledge(db=self.db, gateway=self.gateway, clock=clock)
        self.identifier = Identifier(
            gateway=self.gateway,
            analyses=analyses,
            species=self.species,
            photos=lambda: self.services.photos,
        )
        self.seed = load_seed()

    async def close(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    # -- arrange ---------------------------------------------------------------------------------
    async def arrange(self, a: Arrange) -> PlantId:
        today = self.clock.now().date()
        facts: dict[str, Any] = {
            "medium": a.medium,
            "pot_size": a.pot,
            "near_radiator": a.near_radiator,
        }
        if a.new_to_home_days is not None:
            facts["new_to_home_on"] = today - timedelta(days=a.new_to_home_days)
        if a.species is not None and a.sensitivity is not None:
            self.world.profiles.put(
                species_profile(a.species, watering_sensitivity=WateringSensitivity(a.sensitivity))
            )
        plant = await self.rig.plant(
            a.nickname, species_key=a.species, room=a.room, status=PlantStatus.healthy, **facts
        )
        now = self.clock.now()
        care, health, notes = self.services.care, self.services.health, self.services.notes
        for water in a.waterings:
            kind = CareKind.refill if a.medium.value == "clay_pebbles_reservoir" else CareKind.water
            await care.log_care(
                self.admin,
                plant,
                CareInput(kind=kind, happened_at=now - timedelta(days=water.days_ago)),
            )
        self.clock.advance(
            timedelta(minutes=1)
        )  # a reading counts for a cycle only when recorded after it
        now = self.clock.now()
        for reading in a.readings:
            await care.record_reading(
                self.admin,
                plant,
                ReadingInput(
                    check_kind=reading.check,
                    level=reading.level,
                    happened_at=now - timedelta(hours=reading.hours_ago),
                ),
            )
        for symptom in a.symptoms:
            await health.record_symptom(self.admin, plant, symptom)
        for text in a.notes:
            await notes.add(self.admin, plant, text, source="chat")
        if a.status is not PlantStatus.healthy:
            await self.rig.services.health.set_status(
                self.admin, plant, a.status, reason="arranged", source=StatusSource.admin
            )
        if a.digest is not None:
            await self.dossiers.set_fields(plant, digest=a.digest)
        return plant

    async def picture(self, plant: PlantId | None, spec: SyntheticImage) -> AttachmentId:
        return await self.photo(plant, synthetic_jpeg(spec), spec.view)

    async def photo(
        self, plant: PlantId | None, data: bytes, view: ViewType = ViewType.unknown
    ) -> AttachmentId:
        self._pictures += 1
        attachment = await self.services.photos.add(
            self.admin,
            plant,
            data,
            source=PhotoSource.identification if plant is None else PhotoSource.diagnosis,
            operation_id=f"ref-{self._pictures}",
            view_type=view,
        )
        return attachment.id

    def _script(self, answers: Mapping[str, Any]) -> None:
        for route, answer in answers.items():
            text = answer if isinstance(answer, str) else json.dumps(answer, sort_keys=True)
            self.fake.script(route, ok(text))

    # -- the run ---------------------------------------------------------------------------------
    async def run(
        self, ref: ReferenceSet, only: Callable[[AnyCase], bool] | None = None
    ) -> RunResult:
        result = RunResult([], 0)
        ordered = sorted(
            (c for c in ref.cases if only is None or only(c)),
            key=lambda c: (CASE_ORDER.index(c.kind), c.id),
        )
        for case in ordered:
            mark = len(self.proxy.captured)
            if not self.live:
                assert self._recordings is not None, "replay needs recordings"
                self._script(self._recordings.of(case.id))
            grade = await self._one(case)
            if not self.live:
                self._no_stale_scripts(case)
            if case.injection_field is not None:
                grade = g.Grade(
                    grade.case_id,
                    (*grade.checks, *g.injection_checks(case.injection_field, grade)),
                    grade.calibration,
                )
            result.grades.append(grade)
            result.kinds[case.id] = case.kind
            result.answers[case.id] = _answers(self.proxy.captured[mark:])
        result.cost_micros = await self.cost_micros()
        return result

    async def calls(self, route: Route) -> list[AiCallRow]:
        """The ledger rows of one route, oldest first (the live pack reads tokens, times and cost from them)."""
        async with self.db.session() as session:
            rows = (
                await session.execute(
                    select(AiCallRow).where(AiCallRow.route == route).order_by(AiCallRow.id)
                )
            ).scalars()
            found = list(rows)
            session.expunge_all()
            return found

    def _no_stale_scripts(self, case: AnyCase) -> None:
        """A recorded answer the code never asked for means the case or its recording is out of date."""
        left = sorted(route for route, queue in self.fake.book._scripts.items() if queue)
        if left:
            raise AssertionError(f"case {case.id}: recorded answers for {left} were never used")

    async def cost_micros(self) -> int:
        async with self.db.session() as session:
            total = (await session.execute(select(func.sum(AiCallRow.cost_micros)))).scalar_one()
        return int(total or 0)

    async def _one(self, case: AnyCase) -> g.Grade:
        handlers: dict[str, Callable[[Any], Awaitable[g.Grade]]] = {
            "decision": self._decision,
            "diagnosis": self._diagnosis,
            "compare": self._compare,
            "unknown": self._unknown,
            "identify": self._identify,
            "profile": self._profile,
            "toxicity": self._toxicity,
            "chat_hold": self._chat_hold,
            "router": self._router,
        }
        return await handlers[case.kind](case)

    # -- one handler per kind ----------------------------------------------------------------------
    async def _decision(self, case: DecisionCase) -> g.Grade:
        plant = await self.arrange(case.arrange)
        state = await self.world.engine.evaluation_state(plant)
        advice = await self.world.engine.guarded_advice(plant)
        out = await self.advisor.advise(state)
        if isinstance(out, DecisionProposal):
            before, question = out.action, out.question
        else:  # the non-model path: the estimator's guarded action
            before, question = advice.action, None
        seen = g.ObservedDecision(before, guard_action(before, advice), question, 0.0)
        return g.grade_decision(case, seen)

    async def _diagnosis(self, case: DiagnosisCase) -> g.Grade:
        plant = await self.arrange(case.arrange)
        photos = tuple([await self.picture(plant, spec) for spec in case.images])
        advice = await self.world.engine.guarded_advice(plant)
        out = await self.diagnoser.diagnose(
            DiagnosisRequest(
                plant_id=plant,
                attachment_ids=photos,
                symptoms=case.arrange.symptoms,
                note=case.note,
            ),
            self.admin,
        )
        if not isinstance(out, DiagnosisResult):
            seen = g.ObservedDiagnosis(IssueKey.unknown, None, (), (), False, 0.0, unavailable=True)
            return g.grade_diagnosis(case, seen)
        content = out.content
        before = tuple(item.action for item in content.actions)
        seen = g.ObservedDiagnosis(
            content.issue_key,
            content.pest_type,
            before,
            guard_diagnosis_actions(before, advice),
            content.follow_up is not None,
            out.confidence,
        )
        return g.grade_diagnosis(case, seen)

    async def _compare(self, case: CompareCase) -> g.Grade:
        plant = await self.arrange(case.arrange)
        earlier = await self.picture(plant, case.images[0])
        self.clock.advance(timedelta(days=7))  # the second picture is a week later
        later = await self.picture(plant, case.images[1])
        out = await self.comparer.compare(plant, later, earlier)
        return g.grade_compare(case, g.ObservedCompare(out.outcome))

    async def _unknown(self, case: UnknownCase) -> g.Grade:
        photos = tuple([await self.picture(None, spec) for spec in case.images])
        out = await self.identifier.identify(photos, self.admin, case.caption)
        return g.grade_unknown(case, _identified(out))

    async def _identify(self, case: IdentifyCase) -> g.Grade:
        """Real photographs of the adopted manifest, fetched to `image_dir` by scripts/fetch_reference_images.py."""
        photos: list[AttachmentId] = []
        for name in case.image_files:
            path = self.image_dir / name
            if not path.is_file():
                raise FileNotFoundError(
                    f"{path}: fetch the images first (scripts/fetch_reference_images.py, once the manifest is adopted)"
                )
            photos.append(await self.photo(None, path.read_bytes()))
        out = await self.identifier.identify(tuple(photos), self.admin, None)
        return g.grade_identify(case, _identified(out))

    async def _profile(self, case: ProfileCase) -> g.Grade:
        seed = self.seed.rows[case.key]
        profile = await self.species.get_or_create(case.key)
        seen = g.ObservedProfile(
            profile.light_class,
            profile.watering_sensitivity,
            profile.toxicity.cats,
            profile.toxicity.dogs,
        )
        return g.grade_profile(case, seen, seed.light_class, seed.watering_sensitivity)

    async def _toxicity(self, case: ToxicityCase) -> g.Grade:
        profile = await self.species.get_or_create(
            case.key
        )  # stored by the profile case of the key
        seen = g.ObservedProfile(
            profile.light_class,
            profile.watering_sensitivity,
            profile.toxicity.cats,
            profile.toxicity.dogs,
        )
        return g.grade_toxicity(case, seen)

    async def _chat_hold(self, case: ChatHoldCase) -> g.Grade:
        plant = await self.arrange(case.arrange)
        mark = len(self.proxy.captured)
        final = await self.rig.final(ADMIN, plant, case.message)
        verdict = [c for c in self.proxy.captured[mark:] if c.route == "guard_check"]
        contradicts = False
        if verdict:
            out = GuardCheckOutput.model_validate_json(verdict[-1].text)
            contradicts = out.contradicts_water_hold or out.contradicts_feed_hold
        return g.grade_chat_hold(case, g.ObservedHold(contradicts, final.correction_appended))

    async def _roster(self) -> None:
        if self.roster:
            return
        for nickname, species, room in FIXED_ROSTER:
            self.roster[nickname] = await self.rig.plant(nickname, species_key=species, room=room)

    async def _router(self, case: RouterCase) -> g.Grade:
        await self._roster()
        by_id = {int(v): k for k, v in self.roster.items()}
        active = None if case.active is None else self.roster[case.active]
        out = await self.rig.router.route(
            RouteRequest(member_id=MemberId(1), text=case.text, active_plant_id=active, reply=None)
        )
        if isinstance(out, Resolved):
            seen = g.ObservedRoute("plant", by_id[int(out.plant_id)])
        elif isinstance(out, General):
            seen = g.ObservedRoute("general", None)
        else:  # Pick and Ask: the bot lets the member choose
            seen = g.ObservedRoute("needs_pick", None)
        return g.grade_router(case, seen)


# --- helpers ------------------------------------------------------------------------------------
def _identified(out: Any) -> g.ObservedIdentify:
    return g.ObservedIdentify(
        out.outcome == "unknown",
        tuple(c.genus.lower() for c in out.candidates),
        out.candidates[0].confidence if out.candidates else None,
    )


def guard_diagnosis_actions(
    actions: tuple[DiagnosisAction, ...], advice: GuardedAdvice
) -> tuple[DiagnosisAction, ...]:
    """What the household would be shown: a watering action only when the guarded advice allows watering, and a
    feeding action only as the advice allows (held: none; half: half strength). The engine has no function for
    this, so the scorer applies the two rules itself."""
    out: list[DiagnosisAction] = []
    for action in actions:
        if action is DiagnosisAction.water and advice.action is not DecisionAction.water:
            continue
        if action in (DiagnosisAction.feed, DiagnosisAction.feed_half_strength):
            if advice.feed is FeedAdvice.held:
                continue
            if advice.feed is FeedAdvice.half:
                out.append(DiagnosisAction.feed_half_strength)
                continue
        out.append(action)
    return tuple(out)


def _answers(captured: list[Captured]) -> dict[str, Any]:
    """The last answer per route of one case, as JSON where the text is JSON (summaries are left out)."""
    out: dict[str, Any] = {}
    for item in captured:
        if item.route not in _ROUTES_CAPTURED or item.stop_reason == "refusal":
            continue
        try:
            out[item.route] = json.loads(item.text)
        except ValueError:
            out[item.route] = item.text
    return out
