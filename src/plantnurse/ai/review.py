"""Route `weekly_review`: the weekly review of stressed and critical plants, direct or through the Batch API
(ai-routes.md 11).

The job `ai.weekly_review` builds one request per stressed or critical plant, stamped with the plant's
revision; the job `ai.weekly_review_collect` reads a finished batch. Batch requests carry no `fallbacks` and no
fallback beta (the gateway sees to that); results are matched by `custom_id`; a refused, errored, expired or
canceled item is retried once as a direct call. Results go through T25's `Late`: a plant that changed since the
request was built gets the result as superseded history and nothing else; otherwise the review goes to Health
and the digest to the dossier, once. A failure for one plant never stops the others.
"""

from __future__ import annotations

import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Final, Literal, cast
from zoneinfo import ZoneInfo

from plantnurse.ai.analyses import Analyses, AnalysisKey, StoredAnalysis
from plantnurse.ai.dossier import Dossiers, allow_list
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import BatchItem, Binding, CallContext, Gateway, RouteResult
from plantnurse.ai.guard_context import Ports, build_guard, care_flags
from plantnurse.ai.late import Late
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import decisions as schema
from plantnurse.clock import Clock
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import RouteSpec, WeeklyReviewOutput
from plantnurse.domain.enums import PlanKind, PlantStatus, Route
from plantnurse.domain.errors import AIError
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Plant, StagedPlan
from plantnurse.events import TxSource
from plantnurse.state import JsonValue, StateHandle

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
WEEKLY_REVIEW_MODE: Final[Literal["direct", "batch"]] = (
    "direct"  # starting value (contract: direct)
)
REVIEW_DAYS: Final = 7  # contract: the last 7 household-local days go into the request
BATCH_MAX_AGE: Final = timedelta(hours=24)  # contract: a batch not ended by then is cancelled
MODEL_TEXT_CAP: Final = FENCE_CAPS[
    "digest"
]  # starting value 600: a plan wording or a comparison's evidence
# -------------------------------------------------------------------------------------------------

BATCH_KEY: Final = "weekly_review_batch"
_REVIEWED = (PlantStatus.stressed, PlantStatus.critical)

type Cancel = Callable[[str], Awaitable[None]]
type Mode = Literal["direct", "batch"]
type Item = dict[str, JsonValue]


def week_label(day: datetime) -> str:
    """The ISO week of a household-local date, as in the analyses key: `2026-W49`."""
    iso = day.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def custom_id(plant_id: PlantId, week: str) -> str:
    """`wr-<plant_id>-<YYYYWww>`."""
    return f"wr-{int(plant_id)}-{week.replace('-', '')}"


def _items(batch: dict[str, JsonValue]) -> dict[str, Item]:
    return cast(dict[str, Item], batch["items"])


def _utc(moment: datetime) -> datetime:
    """SQLite hands datetimes back naive; they were stored as UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _plant_of(item: Item) -> PlantId:
    return PlantId(cast(int, item["plant_id"]))


class _Prepared:
    __slots__ = ("key", "parts", "plant")

    def __init__(self, plant: Plant, key: AnalysisKey, parts: Parts) -> None:
        self.plant = plant
        self.key = key
        self.parts = parts


class WeeklyReviewer:
    def __init__(
        self,
        *,
        gateway: Gateway,
        analyses: Analyses,
        late: Late,
        dossiers: Dossiers,
        ports: Ports,
        clock: Clock,
        db: TxSource,
        state: StateHandle,
        cancel: Cancel,
        mode: Mode = WEEKLY_REVIEW_MODE,
        routes: Mapping[Route, RouteSpec] = ROUTES,
        binding: Binding | None = None,
    ) -> None:
        self._gateway = gateway
        self._analyses = analyses
        self._late = late
        self._dossiers = dossiers
        self._ports = ports
        self._clock = clock
        self._db = db
        self._state = state
        self._cancel = cancel
        self._mode = mode
        self._spec = routes[Route.weekly_review]
        self._binding = binding or Binding(
            load_prompt(PROMPT_SHARED), latest_prompt(self._spec.prompt_name), WeeklyReviewOutput
        )

    # -- the weekly job --------------------------------------------------------------------------
    async def run(self, now: datetime) -> None:
        """`ai.weekly_review`: one request per stressed or critical plant not already reviewed this week."""
        week = await self._week(now)
        todo: list[_Prepared] = []
        for plant in await self._ports.inventory.plants():
            if plant.status not in _REVIEWED:
                continue
            try:
                prep = await self._prepare(plant, week, now)
                stored = await self._analyses.get(prep.key)
                if stored is None:  # reuse before calling
                    todo.append(prep)
                else:  # stored but maybe never recorded (a crash or failure between the two writes)
                    async with self._late.lock(prep.key):
                        await self._repair(prep.key, plant.id, plant.revision, stored)
            except Exception as exc:  # one plant's trouble never stops the others
                self._skipped(plant.id, exc)
        if self._mode == "batch" and todo:
            await self._submit(todo, week, now)
        else:
            for prep in todo:
                await self._direct(prep)

    async def collect(self, now: datetime) -> None:
        """`ai.weekly_review_collect`: returns at once with no open batch."""
        batch = await self._load()
        if batch is None:
            return
        batch_id, week = str(batch["batch_id"]), str(batch["week"])
        items = _items(batch)
        old = now - datetime.fromisoformat(str(batch["created_at"])) >= BATCH_MAX_AGE
        results: dict[str, RouteResult | AIError] = {}
        try:
            ended = await self._gateway.batch_ended(batch_id)
            if ended:
                results = await self._gateway.read_batch(
                    Route.weekly_review,
                    batch_id,
                    {cid: self._batch_item(cid, _plant_of(i)) for cid, i in items.items()},
                )
            elif old:
                await self._cancel(batch_id)  # its items are retried directly below
            else:
                return
        except AIError as exc:
            logger.warning("weekly review batch not read", extra={"error_type": type(exc).__name__})
            if not old:
                return  # the next tick tries again
            # unreadable for 24 h: give up, or the open batch blocks every later one (_submit)
            with contextlib.suppress(AIError):
                await self._cancel(batch_id)
            results = {}
        for cid, item in items.items():
            try:
                await self._deliver(cid, item, week, now, results.get(cid))
            except Exception as exc:
                self._skipped(_plant_of(item), exc)
        await self._clear()

    async def purge_plant(self, plant_id: PlantId) -> None:
        """`ai.review_purge_plant`: drop the plant's items from the open batch."""
        batch = await self._load()
        if batch is None:
            return
        items = {cid: i for cid, i in _items(batch).items() if _plant_of(i) != plant_id}
        if len(items) == len(_items(batch)):
            return
        if items:
            await self._save({**batch, "items": cast(JsonValue, items)})
        else:
            await self._clear()

    # -- building a request ----------------------------------------------------------------------
    async def _week(self, now: datetime) -> str:
        zone = ZoneInfo(await self._ports.household.time_zone())
        return week_label(now.astimezone(zone))

    def _key(self, plant_id: PlantId, revision: int, week: str) -> AnalysisKey:
        return AnalysisKey(
            route=Route.weekly_review,
            model=self._spec.model,
            effort=self._spec.effort,
            prompt_shared=self._binding.a.version,
            prompt_route=self._binding.r.version,
            schema_hash=schema.wire(WeeklyReviewOutput)[1],
            image_hashes=(),
            extra={"plant_id": plant_id, "plant_revision": revision, "week": week},
        )

    async def _prepare(self, plant: Plant, week: str, now: datetime) -> _Prepared:
        dossier = await self._dossiers.ensure(plant.id)
        guard = await build_guard(self._ports, self._clock, plant)
        parts = Parts(
            dossier=dossier.text,
            input_text=await self._week_text(plant, now),
            guard=guard.text,
            allow=allow_list(dossier.text),
        )
        return _Prepared(plant, self._key(plant.id, plant.revision, week), parts)

    async def _week_text(self, plant: Plant, now: datetime) -> str:
        ports = self._ports
        zone = ZoneInfo(await ports.household.time_zone())
        # 7 household-local days back at the same wall-clock time, not 168 real hours (a clock change
        # moves the window start by an hour: ai-routes.md 11, CLAUDE.md "Time")
        since = (now.astimezone(zone) - timedelta(days=REVIEW_DAYS)).astimezone(UTC)

        def day(at: datetime) -> str:
            return at.astimezone(zone).date().isoformat()

        def text(label: str, value: str, cap: int) -> str:
            return fence(label, "model", value, cap)

        lines = [f"Review window: the last {REVIEW_DAYS} days", f"Status now: {plant.status.value}"]
        lines.append("Status changes:")
        changes = sorted(
            await ports.health.status_history(plant.id, since=since), key=lambda h: h.happened_at
        )
        lines.extend(
            f"- {day(h.happened_at)} {h.old_status.value if h.old_status else 'none'} to "
            f"{h.new_status.value if h.new_status else 'none'}"
            + (
                ""
                if not h.reason
                else f": {fence('status_reason', 'user', h.reason, FENCE_CAPS['other'])}"
            )
            for h in changes
        )
        lines.extend(["- none"] if not changes else [])
        readings = sorted(
            await ports.care.readings(plant.id, since=since), key=lambda r: r.happened_at
        )
        lines.append("Readings:")
        lines.extend(
            f"- {day(r.happened_at)} {r.check_kind.value}: {r.level.value} ({r.meaning.value})"
            for r in readings
        )
        lines.extend(["- none"] if not readings else [])
        entries = sorted(
            await ports.care.entries(plant.id, since=since), key=lambda e: e.happened_at
        )
        lines.append("Care:")
        lines.extend(
            f"- {day(e.happened_at)} {e.kind.value}"
            + ("" if e.amount_ml is None else f", {e.amount_ml} ml")
            + care_flags(e)
            for e in entries
        )
        lines.extend(["- none"] if not entries else [])
        symptoms = await ports.health.open_symptoms(plant.id)
        lines.append("Open symptoms:")
        lines.extend(
            f"- {s.kind.value} since {day(s.observed_at)}"
            + (
                ""
                if not s.note
                else f": {fence('symptom_note', 'user', s.note, FENCE_CAPS['symptom_note'])}"
            )
            for s in symptoms
        )
        lines.extend(["- none"] if not symptoms else [])
        compared = [
            c for c in await ports.health.photo_comparisons(plant.id) if c.recorded_at >= since
        ]
        lines.append("Photo comparisons recorded:")
        lines.extend(
            f"- {day(c.recorded_at)} {c.outcome.value}: {text('comparison_evidence', c.evidence, MODEL_TEXT_CAP)}"
            for c in sorted(compared, key=lambda c: c.recorded_at)
        )
        lines.extend(["- none"] if not compared else [])
        lines.extend(await self._plan_lines(plant.id))
        return "\n".join(lines)

    async def _plan_lines(self, plant_id: PlantId) -> list[str]:
        plans = await self._ports.health.plans(plant_id, kinds=(PlanKind.staged, PlanKind.rescue))
        if not plans:
            return ["Latest plan: none"]
        latest = max(plans, key=lambda p: (p.happened_at, p.id))
        plan = StagedPlan.model_validate(latest.payload)
        lines = ["Latest plan stages:"]
        for s in plan.stages:
            expect = "" if s.observation is None else f" (should show: {s.observation.value})"
            lines.append(
                f"- day {s.day_offset}: {s.action.value}: "
                f"{fence('plan_wording', 'model', s.wording, MODEL_TEXT_CAP)}{expect}"
            )
        return lines

    # -- calling ---------------------------------------------------------------------------------
    async def _direct(self, prep: _Prepared) -> None:
        """One call with fallbacks; the result lands once. A failure skips the plant this week."""
        plant = prep.plant
        try:
            async with self._late.lock(prep.key):
                if await self._analyses.get(prep.key) is not None:
                    return
                result = await self._gateway.run(
                    Route.weekly_review,
                    prep.parts,
                    binding=self._binding,
                    postprocess=schema.clamp_review(),
                    ctx=CallContext(plant_id=plant.id),
                )
                await self._land(prep.key, plant.id, plant.revision, result)
        except Exception as exc:  # one plant's trouble never stops the others
            self._skipped(plant.id, exc)

    async def _submit(self, todo: list[_Prepared], week: str, now: datetime) -> None:
        if await self._load() is not None:
            logger.warning("weekly review batch still open; none created")
            return
        items = {
            custom_id(p.plant.id, week): BatchItem(
                custom_id(p.plant.id, week),
                p.parts,
                self._binding,
                schema.clamp_review(),
                CallContext(plant_id=p.plant.id),
            )
            for p in todo
        }
        try:
            batch_id = await self._gateway.submit_batch(Route.weekly_review, list(items.values()))
        except AIError as exc:  # the Batch API is out of reach: review directly instead
            logger.warning(
                "weekly review batch not created", extra={"error_type": type(exc).__name__}
            )
            for prep in todo:
                await self._direct(prep)
            return
        await self._save(
            {
                "batch_id": batch_id,
                "week": week,
                "created_at": now.isoformat(),
                "items": {
                    custom_id(p.plant.id, week): {
                        "plant_id": int(p.plant.id),
                        "plant_revision": p.plant.revision,
                        "retried": False,
                    }
                    for p in todo
                },
            }
        )

    def _batch_item(self, cid: str, plant_id: PlantId) -> BatchItem:
        """What the gateway needs to read an item back: its binding and clamp, not the request."""
        return BatchItem(
            cid, Parts(input_text="batch item"), self._binding, schema.clamp_review(),
            CallContext(plant_id=plant_id),
        )  # fmt: skip

    async def _deliver(
        self, cid: str, item: Item, week: str, now: datetime, outcome: RouteResult | AIError | None
    ) -> None:
        plant_id, revision = _plant_of(item), cast(int, item["plant_revision"])
        key = self._key(plant_id, revision, week)
        async with self._late.lock(key):
            stored = await self._analyses.get(key)
            if stored is not None:  # delivered before: nothing to call or apply twice
                await self._repair(key, plant_id, revision, stored)
                return
            if isinstance(outcome, RouteResult) and outcome.ok:
                await self._land(key, plant_id, revision, outcome)
                return
        refused = isinstance(outcome, RouteResult) and outcome.outcome == "refused"
        if (outcome is None or isinstance(outcome, AIError) or refused) and not item["retried"]:
            item["retried"] = True
            await self._mark_retried(cid)
            await self._retry(plant_id, week, now)
            return
        logger.warning("weekly review skipped this week", extra={"plant_id": int(plant_id)})

    async def _retry(self, plant_id: PlantId, week: str, now: datetime) -> None:
        """A direct call for a plant whose batch item failed, built from the plant as it is now."""
        plant = await self._ports.inventory.plant(plant_id)
        if plant.archived_at is None and plant.status in _REVIEWED:
            await self._direct(await self._prepare(plant, week, now))

    async def _land(
        self, key: AnalysisKey, plant_id: PlantId, revision: int, result: RouteResult
    ) -> None:
        """Store a result and apply it once, or keep it as superseded history. Caller holds the key's lock."""
        output = result.output
        if not result.ok or not isinstance(output, WeeklyReviewOutput):
            logger.warning(
                "weekly review not usable",
                extra={"plant_id": int(plant_id), "outcome": result.outcome},
            )
            return
        applicable = await self._late.revision_open(self._ports.inventory, plant_id, revision)
        await self._late.store(
            key,
            output.model_dump(mode="json"),
            served_model=result.served_model,
            fallback_served=result.fallback_served,
            plant_id=plant_id,
            plant_revision=revision,
            applicable=applicable,
            defer_apply=True,
        )
        if applicable:
            await self._apply(plant_id, output)
            await self._analyses.mark_applied(key)

    async def _apply(
        self, plant_id: PlantId, output: WeeklyReviewOutput, recorded_since: datetime | None = None
    ) -> None:
        """The digest (idempotent) first, then the review (a plain insert plus an event: `_repair` checks
        `recorded_since` so a repeat after a crash before `mark_applied` does not record it twice)."""
        await self._dossiers.set_fields(plant_id, digest=output.health_digest)
        if recorded_since is not None:
            latest = await self._ports.health.latest_review(plant_id)
            if (
                latest is not None
                and latest.recorded_at >= _utc(recorded_since)
                and latest.payload == output.review.model_dump(mode="json")
            ):
                return  # recorded by the attempt that died before `mark_applied`
        await self._ports.health.record_review(SYSTEM, plant_id, output.review)

    async def _repair(
        self, key: AnalysisKey, plant_id: PlantId, revision: int, stored: StoredAnalysis
    ) -> None:
        """A stored result is applied only after `applied` is set, so one still not applied (and not
        superseded) was never recorded: record it now, with no API call (the repair path of diagnose, compare
        and rescue). Caller holds the key's lock."""
        if (
            stored.applied
            or stored.superseded
            or not await self._late.revision_open(self._ports.inventory, plant_id, revision)
        ):
            return
        await self._apply(
            plant_id, WeeklyReviewOutput.model_validate(stored.result), stored.created_at
        )
        await self._analyses.mark_applied(key)

    @staticmethod
    def _skipped(plant_id: PlantId, exc: Exception) -> None:
        logger.warning(
            "weekly review skipped this week",
            extra={"plant_id": int(plant_id), "error_type": type(exc).__name__},
        )

    # -- package_state `weekly_review_batch` ------------------------------------------------------
    async def _load(self) -> dict[str, JsonValue] | None:
        async with self._db.session() as session:
            value = await self._state.get(session, BATCH_KEY)
        return value if isinstance(value, dict) else None

    async def _save(self, value: dict[str, JsonValue]) -> None:
        async with self._db.transaction() as session:
            await self._state.set(session, BATCH_KEY, value)

    async def _clear(self) -> None:
        async with self._db.transaction() as session:
            await self._state.delete(session, BATCH_KEY)

    async def _mark_retried(self, cid: str) -> None:
        batch = await self._load()
        if batch is None:
            return
        items = _items(batch)
        if cid in items:
            items[cid]["retried"] = True
            await self._save(batch)
