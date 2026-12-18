"""Recovery episodes, rescue plans, staged plans, weekly photos, upgrades and stalls (care-advisor.md section 6)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from plantnurse.care import constants as k
from plantnurse.care.copy import CARE
from plantnurse.care.deps import Deps
from plantnurse.care.pests import Pests
from plantnurse.care.store import Protocol, Store
from plantnurse.care.wording import EN, date_text
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import RescuePlanResult
from plantnurse.domain.care_advisor import (
    PlanStepView,
    PlanView,
    RecoveryEpisode,
    UpgradeSuggestion,
)
from plantnurse.domain.enums import (
    ComparisonOutcome,
    DecisionAction,
    DiagnosisAction,
    GrowingMedium,
    IssueKey,
    Language,
    ObservationKind,
    PlanKind,
    PlantStatus,
    PositiveSign,
    ProtocolKind,
    ProtocolState,
    ReadingLevel,
    RescueState,
    SecondOpinionReason,
    StandingRiskKind,
    SymptomKind,
    TaskKind,
    TaskOrigin,
    TaskState,
    ViewType,
)
from plantnurse.domain.errors import AIError
from plantnurse.domain.ids import DiagnosisId, OccurrenceId, PlantId, ProtocolId
from plantnurse.domain.services import (
    DiagnosisContent,
    Occurrence,
    Plant,
    SecondOpinion,
    StagedPlan,
)

OPEN = (TaskState.open, TaskState.snoozed)
FEED_ACTIONS = (DiagnosisAction.feed, DiagnosisAction.feed_half_strength)
NO_OCCURRENCE = (DiagnosisAction.water, DiagnosisAction.withhold_water, *FEED_ACTIONS)
OBSERVED_POSITIVE = ("better", "new_growth", "symptom_gone")
CHECK_IN_KINDS = (TaskKind.follow_up, TaskKind.rescue_checkpoint)  # the kinds care-rules.md 8 names


@dataclass(frozen=True)
class Stage:
    index: int
    day_offset: int
    action: DiagnosisAction
    wording: str
    observation: ObservationKind | None
    own: str | None = None  # catalog key when care wrote the wording itself (not the model)


@dataclass(frozen=True)
class Outcome:
    kind: TaskKind | None  # None: no occurrence
    held: bool = False
    key: str | None = None  # catalog key of the reason, which also replaces the plan's wording


def cut_at_word(text: str, cap: int) -> str:
    """`text` cut to at most `cap` characters at a word boundary, with an ellipsis when cut."""
    if len(text) <= cap:
        return text
    head = text[: cap - 1]
    space = head.rfind(" ")
    if space > 0:
        head = head[:space]
    return head.rstrip() + "…"


def stages_of(plan: StagedPlan) -> list[Stage]:
    return [
        Stage(i, s.day_offset, s.action, s.wording, s.observation)
        for i, s in enumerate(plan.stages)
    ]


def derive_stages(content: DiagnosisContent) -> list[Stage]:
    """A diagnosis without a staged plan: each typed action at day 0, then the checkpoints (rule 3)."""
    out: list[tuple[int, DiagnosisAction, str, ObservationKind | None, str | None]] = [
        (0, a.action, a.wording, None, None)
        for a in content.actions
        if a.action is not DiagnosisAction.observe
    ]
    watch = content.follow_up.observation if content.follow_up else ObservationKind.new_growth
    checkpoint = CARE.t(EN, "plan.checkpoint")  # stored in the task payload: English
    out += [
        (d, DiagnosisAction.observe, checkpoint, watch, "plan.checkpoint")
        for d in k.CHECKPOINT_DAYS
    ]
    return [Stage(i, *row) for i, row in enumerate(out)]


class Recovery:
    def __init__(self, deps: Deps, store: Store, pests: Pests) -> None:
        self.d = deps
        self.s = store
        self.pests = pests

    # -- episodes ------------------------------------------------------------------------------
    async def active(self, plant_id: PlantId) -> Protocol | None:
        return await self.s.active(plant_id, ProtocolKind.recovery)

    def _fresh(self, started_at: datetime, rescue: RescueState) -> dict[str, Any]:
        return {
            "rescue": rescue.value,
            "rescue_attempts": 0,
            "rescue_plan_log_id": None,
            "stall_clock_from": started_at.isoformat(),
            "second_opinion_requested_at": None,
            "second_opinion_queued": False,
            "suggested": None,
        }

    async def on_status_changed(self, event: ev.StatusChangedEvent) -> None:
        episode = await self.active(event.plant_id)
        new = event.new_status
        current = (await self.d.inventory.plant(event.plant_id)).status
        if current is PlantStatus.healthy:
            new = (
                PlantStatus.healthy
            )  # a late or repeated event must not start an episode for a healthy plant
        elif new is PlantStatus.healthy and await self._outdated(event):
            return  # a late or repeated healthy event must not end the episode of a plant sick again
        if new is PlantStatus.healthy:
            if episode is not None:
                await self._end_episode(episode)
            return
        critical = new is PlantStatus.critical
        if episode is None:
            await self.s.start_protocol(
                event.plant_id,
                ProtocolKind.recovery,
                self._fresh(
                    event.occurred_at,
                    RescueState.requested if critical else RescueState.not_requested,
                ),
                started_at=event.occurred_at,
            )
            return
        episode.data["suggested"] = None
        if critical and episode.data["rescue"] == RescueState.not_requested.value:
            episode.data["rescue"] = RescueState.requested.value
        await self.s.save(episode)

    async def _outdated(self, event: ev.StatusChangedEvent) -> bool:
        """The plant's current status was set at or after this event: the event is a replay of an earlier change."""
        history = await self.d.health.status_history(event.plant_id)
        return bool(history) and event.occurred_at <= max(
            history[0].happened_at, history[0].recorded_at
        )

    async def _end_episode(self, episode: Protocol) -> None:
        """The plant is healthy: cancel the episode's photo requests and complete it (rule 1)."""
        for occ in await self.d.tasks.open_for_plant(episode.plant_id):
            if (
                occ.kind is TaskKind.photo_request
                and (occ.source_ref or "") == f"episode:{episode.id}"
            ):
                await self.d.tasks.cancel(SYSTEM, occ.id, reason="episode_ended")
        await self.s.end(episode, ProtocolState.completed)

    async def on_restored(self, plant_id: PlantId) -> None:
        plant = await self.d.inventory.plant(plant_id)
        if plant.status is not PlantStatus.healthy and await self.active(plant_id) is None:
            critical = plant.status is PlantStatus.critical
            now = self.d.now()
            await self.s.start_protocol(
                plant_id,
                ProtocolKind.recovery,
                self._fresh(now, RescueState.requested if critical else RescueState.not_requested),
            )

    async def on_archived(self, plant_id: PlantId) -> None:
        episode = await self.active(plant_id)
        if episode is not None:
            await self.s.end(episode, ProtocolState.cancelled)

    # -- positive signs and the stall clock ------------------------------------------------------
    async def signs(
        self, plant_id: PlantId, since: datetime
    ) -> list[tuple[datetime, PositiveSign]]:
        """Non-voided growth entries and "better" photo comparisons from the Health protocol."""
        out = [
            (g.happened_at, PositiveSign.growth)
            for g in await self.d.health.growth(plant_id, since=since)
        ]
        out += [
            (c.recorded_at, PositiveSign.photo_better)
            for c in await self.d.health.photo_comparisons(plant_id)
            if c.outcome is ComparisonOutcome.better and c.recorded_at >= since
        ]
        return sorted(out)

    async def _answers(self, plant_id: PlantId, since: datetime) -> list[tuple[datetime, str]]:
        """(answer time, answer) of the follow-ups and checkpoints answered since (care-rules.md 8)."""
        zone = await self.d.zone()
        found = await self.d.tasks.resolved_between(
            since.astimezone(zone).date(), await self.d.today()
        )
        return [
            (o.resolved_at, str(o.payload["observed"]))
            for o in found
            if o.plant_id == plant_id
            and o.kind in CHECK_IN_KINDS
            and o.state is TaskState.done
            and o.resolved_at is not None
            and o.resolved_at >= since
            and o.payload is not None
            and "observed" in o.payload
        ]

    async def _observed_at(self, plant_id: PlantId, since: datetime) -> list[datetime]:
        """Answers that report progress: they restart the stall clock (care-advisor.md 6 rule 7)."""
        return [
            at for at, answer in await self._answers(plant_id, since) if answer in OBSERVED_POSITIVE
        ]

    async def _worse_at(self, plant_id: PlantId, since: datetime) -> list[datetime]:
        """Answers "worse": a symptom observation for the upgrade suggestion (rule 6)."""
        return [at for at, answer in await self._answers(plant_id, since) if answer == "worse"]

    async def clock_from(self, proto: Protocol) -> datetime:
        start = datetime.fromisoformat(proto.data["stall_clock_from"])
        latest = [at for at, _ in await self.signs(proto.plant_id, start)]
        latest += await self._observed_at(proto.plant_id, start)
        return max([start, *latest])

    async def stall_due_on(self, clock: datetime) -> date:
        zone = await self.d.zone()
        base = clock.astimezone(zone).date()
        if (base + k.STALL_AFTER).month in await self.d.dark_months():
            return base + k.STALL_AFTER_DARK
        return base + k.STALL_AFTER

    async def episode(self, plant_id: PlantId) -> RecoveryEpisode | None:
        proto = await self.active(plant_id)
        if proto is None:
            return None
        data = proto.data
        started_on = await self.d.local(proto.started_at)
        clock = await self.clock_from(proto)
        asked = data.get("second_opinion_requested_at")
        return RecoveryEpisode(
            episode_id=proto.id,
            plant_id=plant_id,
            started_at=proto.started_at,
            started_on=started_on,
            hold_in_place_until=started_on + timedelta(days=k.HOLD_IN_PLACE_DAYS),
            rescue=RescueState(data["rescue"]),
            rescue_plan_log_id=data.get("rescue_plan_log_id"),
            stall_clock_from=clock,
            stall_due_on=await self.stall_due_on(clock),
            second_opinion_requested_at=datetime.fromisoformat(asked) if asked else None,
        )

    # -- AI requests (the care.ai_requests job) --------------------------------------------------
    async def ai_requests(self) -> None:
        ai = self.d.intelligence
        if ai is None:
            return
        for listed in await self.s.protocols(
            kind=ProtocolKind.recovery, state=ProtocolState.active
        ):
            proto = listed
            if proto.data["rescue"] == RescueState.requested.value:
                attempts = int(proto.data["rescue_attempts"]) + 1
                try:
                    result = await ai.rescue_plan(proto.plant_id, proto.id, SYSTEM)
                except AIError:
                    result = None
                if isinstance(result, RescuePlanResult):
                    fields: dict[str, Any] = {
                        "rescue": RescueState.received.value,
                        "rescue_plan_log_id": result.health_log_id,
                    }
                else:
                    fields = {"rescue": RescueState.unavailable.value}
                patched = await self._patch(proto.id, rescue_attempts=attempts, **fields)
                if patched is None:
                    continue  # the episode ended during the call
                proto = patched
            if proto.data.get("second_opinion_queued") and not proto.data.get(
                "second_opinion_requested_at"
            ):
                try:
                    opinion = await ai.second_opinion(
                        proto.plant_id, SecondOpinionReason.stalled_recovery, SYSTEM
                    )
                except AIError:
                    opinion = None
                now = self.d.now().isoformat()
                fields = {
                    "second_opinion_queued": False,
                    "second_opinion_attempts": int(proto.data.get("second_opinion_attempts", 0))
                    + 1,
                }
                if opinion is not None and opinion.kind == "second_opinion":
                    fields["second_opinion_requested_at"] = now
                    fields["stall_clock_from"] = now
                await self._patch(proto.id, **fields)

    async def _patch(self, protocol_id: ProtocolId, **fields: Any) -> Protocol | None:
        """Write fields onto the stored protocol after an AI call, so data written meanwhile survives.

        Returns None when the episode ended during the call.
        """
        fresh = await self.s.protocol(protocol_id)
        if fresh is None or fresh.state is not ProtocolState.active:
            return None
        fresh.data.update(fields)
        await self.s.save(fresh)
        return fresh

    # -- the daily checks ------------------------------------------------------------------------
    async def daily(self) -> None:
        for proto in await self.s.protocols(kind=ProtocolKind.recovery, state=ProtocolState.active):
            plant = await self.d.inventory.plant(proto.plant_id)
            if plant.archived_at is not None or not await self._live(proto):
                continue
            if plant.status is PlantStatus.healthy:
                # a row v1.0.0 left active on a healthy plant: end it, no request once healthy (rule 5)
                await self._end_episode(proto)
                continue
            data = proto.data
            if (
                data["rescue"] == RescueState.unavailable.value
                and plant.status is PlantStatus.critical
                and int(data["rescue_attempts"]) < k.RESCUE_ATTEMPTS
            ):
                data["rescue"] = RescueState.requested.value
                await self.s.save(proto)
            await self._progress_photo(proto, plant)
            if await self._live(proto):  # the plant may have turned healthy meanwhile
                await self._upgrade(proto, plant)
                await self._stall(proto)

    async def _live(self, proto: Protocol) -> bool:
        """The episode is still active in the store: the daily list was read before earlier awaits."""
        fresh = await self.s.protocol(proto.id)
        return fresh is not None and fresh.state is ProtocolState.active

    async def _photo_payload(self, plant_id: PlantId, text: str) -> dict[str, Any]:
        """The view and reference of the plant's latest photo, else a whole-plant view (rule 5)."""
        view, reference = ViewType.whole_plant, None
        latest = await self.d.photos.attachments(plant_id, limit=1)
        if latest:
            reference = int(latest[0].id)
            if latest[0].view_type is not ViewType.unknown:
                view = latest[0].view_type
        return {"view_type": view.value, "reference_attachment_id": reference, "text": text}

    async def _progress_photo(self, proto: Protocol, plant: Plant) -> None:
        """One photo request per 7 days while critical, 14 while stressed, by the status on the day (rule 5)."""
        if not await self._live(proto):
            return  # the episode ended since the daily job listed it (rule 5: no request once healthy)
        data = proto.data
        started_on = await self.d.local(proto.started_at)
        last = date.fromisoformat(data["photo_due"]) if data.get("photo_due") else started_on
        step = (
            k.PHOTO_EVERY_DAYS_CRITICAL
            if plant.status is PlantStatus.critical
            else k.PHOTO_EVERY_DAYS_STRESSED
        )
        due = last + timedelta(days=step)
        if await self.d.today() < due:
            return
        n = int(data.get("photo_n", 0)) + 1
        made = await self.d.occurrence(
            proto.plant_id,
            TaskKind.photo_request,
            TaskOrigin.photo_request,
            max(due, await self.d.today()),  # a late one is due the day it is created (rule 5b)
            f"care:photo:{proto.id}:{n}",
            source_ref=f"episode:{proto.id}",
            payload=await self._photo_payload(proto.plant_id, CARE.t(EN, "plan.photo")),
        )
        await self._supersede_other_photos(made)
        data["photo_n"], data["photo_due"] = n, made.due_on.isoformat()
        await self.s.save(proto)

    async def _supersede_other_photos(self, keep: Occurrence) -> None:
        """One open photo request per plant: a new one supersedes the others (rule 5b)."""
        if keep.state not in OPEN:
            return  # a repeat run met a request already resolved: it replaces nothing
        for occ in await self.d.tasks.open_for_plant(keep.plant_id):
            if occ.kind is TaskKind.photo_request and occ.id != keep.id:
                await self.d.tasks.supersede(SYSTEM, occ.id, by=keep.id)

    async def risk_photos(self) -> None:
        """A healthy plant with a leaf-visible open risk gets a photo request every 30 days (rule 5a)."""
        today = await self.d.today()
        for plant in await self.d.inventory.plants():
            ref = f"risk_photo:{plant.id}"
            opened = [
                r.opened_at for r in await self.s.risks_of(plant.id) if r.kind in k.RISK_PHOTO_KINDS
            ]
            if not opened:  # also during an episode: a photo for a closed risk must not linger
                for occ in await self.d.tasks.open_for_plant(plant.id):
                    if occ.kind is TaskKind.photo_request and occ.source_ref == ref:
                        await self.d.tasks.cancel(SYSTEM, occ.id, reason="risk_closed")
                continue
            if plant.status is not PlantStatus.healthy or await self.active(plant.id) is not None:
                continue  # rule 5 applies while stressed or critical
            anchor = await self.d.local(min(opened))
            n = (today - anchor).days // k.RISK_PHOTO_EVERY_DAYS
            if n < 1:
                continue
            due = anchor + timedelta(days=k.RISK_PHOTO_EVERY_DAYS * n)
            made = await self.d.occurrence(
                plant.id,
                TaskKind.photo_request,
                TaskOrigin.photo_request,
                max(due, today),  # created late: due today; the key keeps the nominal day
                f"care:photo:risk:{plant.id}:{due.isoformat()}",
                source_ref=ref,
                payload=await self._photo_payload(plant.id, CARE.t(EN, "plan.risk_photo")),
            )
            await self._supersede_other_photos(made)

    async def _withdrawn(self, plant_id: PlantId, suggested_at: datetime) -> bool:
        """A symptom observed or recorded, or a check-in answered worse, since the suggestion (rule 6).

        Read live, so a same-day symptom counts before the next daily run. A backdated symptom
        recorded after the suggestion counts too: it falsifies "no new symptoms for 14 days". A
        timestamp equal to `suggested_at` cannot predate it (the daily run refuses to suggest after
        any symptom in the last 14 days), so `>=` is exact.
        """
        if any(
            suggested_at <= max(s.observed_at, s.recorded_at)
            for s in await self.d.health.symptoms(plant_id, include_closed=True)
        ):
            return True
        return bool(await self._worse_at(plant_id, suggested_at))

    async def _upgrade(self, proto: Protocol, plant: Plant) -> None:
        kept = proto.data.get("suggested")
        if kept is not None and not await self._withdrawn(
            plant.id, datetime.fromisoformat(kept["suggested_at"])
        ):
            return  # a withdrawn suggestion falls through: the conditions are checked anew
        now, clean = self.d.now(), k.UPGRADE_CLEAN
        history = await self.d.health.status_history(plant.id)
        if not history or now - history[0].happened_at < clean:
            return
        symptoms = await self.d.health.symptoms(
            plant.id, since=proto.started_at, include_closed=True
        )
        worse = await self._worse_at(plant.id, proto.started_at)
        last_symptom = max([*(s.observed_at for s in symptoms), *worse], default=None)
        if last_symptom is not None and now - last_symptom < clean:
            return
        floor = max(proto.started_at, last_symptom) if last_symptom else proto.started_at
        signs = [s for s in await self.signs(plant.id, floor) if s[0] > floor]
        if not signs:
            return
        at, sign = signs[-1]
        to = PlantStatus.stressed if plant.status is PlantStatus.critical else PlantStatus.healthy
        proto.data["suggested"] = {
            "from_status": plant.status.value,
            "to_status": to.value,
            "positive_sign": sign.value,
            "positive_sign_at": at.isoformat(),
            "suggested_at": now.isoformat(),
        }
        await self.s.save_and_emit(
            proto,
            ev.UpgradeSuggestedEvent,
            plant_id=plant.id,
            from_status=plant.status,
            to_status=to,
        )

    async def _stall(self, proto: Protocol) -> None:
        data = proto.data
        if (
            data.get("second_opinion_requested_at")
            or data.get("second_opinion_queued")
            or int(data.get("second_opinion_attempts", 0)) >= k.SECOND_OPINION_ATTEMPTS
        ):
            return  # a call that failed is retried a few times, not every day for the rest of the episode
        due = await self.stall_due_on(await self.clock_from(proto))
        if await self.d.today() >= due:
            data["second_opinion_queued"] = True
            await self.s.save(proto)

    async def upgrade_suggestion(
        self, plant_id: PlantId, lang: Language = EN
    ) -> UpgradeSuggestion | None:
        plant = await self.d.inventory.plant(plant_id)
        proto = await self.active(plant_id)
        sug = proto.data.get("suggested") if proto is not None else None
        if not sug or PlantStatus(sug["from_status"]) is not plant.status:
            return None
        if await self._withdrawn(plant_id, datetime.fromisoformat(sug["suggested_at"])):
            return None
        to = PlantStatus(sug["to_status"])
        sign = PositiveSign(sug["positive_sign"])
        at = datetime.fromisoformat(sug["positive_sign_at"])
        when = date_text(lang, await self.d.local(at))
        return UpgradeSuggestion(
            plant_id=plant_id,
            from_status=plant.status,
            to_status=to,
            positive_sign=sign,
            positive_sign_at=at,
            suggested_at=datetime.fromisoformat(sug["suggested_at"]),
            key=f"upgrade.{to.value}",
            text=CARE.n(
                lang,
                "upgrade.growth" if sign is PositiveSign.growth else "upgrade.photo",
                k.UPGRADE_CLEAN.days,
                when=when,
                status=CARE.t(lang, f"status.{to.value}"),
            ),
        )

    # -- plans -----------------------------------------------------------------------------------
    async def _context(self, plant_id: PlantId, issue: IssueKey | None) -> dict[str, Any]:
        risks = {r.kind for r in await self.s.risks_of(plant_id)}
        soft = any(
            s.kind is SymptomKind.soft_stem for s in await self.d.health.open_symptoms(plant_id)
        )
        current = (await self.d.care.care_cycle(plant_id)).current_reading
        return {
            "issue": issue,
            "risks": risks,
            "soft_stem": soft,
            "wet": current is not None and current.level is ReadingLevel.wet,
            "pest": await self.pests.active(plant_id) is not None,
        }

    def _decide(self, st: Stage, ctx: dict[str, Any], hold_until: date, starts_on: date) -> Outcome:
        """What a stage becomes: an occurrence kind, nothing, or a held step (rules 3 and the repot rule)."""
        action = st.action
        if action is DiagnosisAction.repot:
            issue = ctx["issue"]
            allowed = (
                (issue is not None and issue.value in k.REPOT_KEEP_ISSUES)
                or (issue is IssueKey.overwatering_or_root_rot and (ctx["soft_stem"] or ctx["wet"]))
                or bool(
                    ctx["risks"]
                    & {
                        StandingRiskKind.no_drainage,
                        StandingRiskKind.pot_too_large,
                        StandingRiskKind.chronically_wet,
                        StandingRiskKind.outgrown_pot,
                    }
                )
            )
            if not allowed:
                return Outcome(None, True, "plan.repot_held")
        if (
            action is DiagnosisAction.move
            and starts_on + timedelta(days=st.day_offset) < hold_until
            and ctx["issue"] not in (IssueKey.low_light, IssueKey.scorch)
        ):
            return Outcome(None, True, "plan.move_held")
        if st.observation is not None:
            return Outcome(TaskKind.rescue_checkpoint)
        if action in NO_OCCURRENCE:
            return Outcome(None)
        if action is DiagnosisAction.isolate:  # the pest protocol owns its own isolate (QA round 5)
            return Outcome(None if ctx["pest"] else TaskKind.isolate)
        if action is DiagnosisAction.treat_pests:
            return Outcome(None if ctx["pest"] else TaskKind.pest_treatment)
        return Outcome(TaskKind.rescue_checkpoint)

    async def stage_plan(
        self,
        plant: Plant,
        stages: list[Stage],
        starts_on: date,
        source_ref: str,
        key_prefix: str,
        issue: IssueKey | None,
    ) -> None:
        episode = await self.episode(plant.id)
        hold_until = episode.hold_in_place_until if episode else starts_on
        ctx = await self._context(plant.id, issue)
        await self._remember_start(plant.id, source_ref, starts_on)
        for st in stages:
            out = self._decide(st, ctx, hold_until, starts_on)
            if out.kind is None:
                continue
            await self.d.occurrence(
                plant.id,
                out.kind,
                TaskOrigin.rescue_checkpoint,
                starts_on + timedelta(days=st.day_offset),
                f"{key_prefix}:{st.index}",
                source_ref=source_ref,
                payload={"action": st.action.value, "wording": st.wording, "index": st.index},
                observation=st.observation,
            )
        for occ in await self.d.tasks.open_for_plant(plant.id):
            ref = occ.source_ref or ""
            if (
                occ.origin is TaskOrigin.rescue_checkpoint
                and ref != source_ref
                and ref.startswith(("plan:", "diagnosis:"))
            ):
                await self.d.tasks.supersede(SYSTEM, occ.id)

    async def _remember_start(self, plant_id: PlantId, ref: str, starts_on: date) -> None:
        """Keep the plan's local start date with the episode: a later move of the household city must not
        shift the dates of a plan that was dated when it was recorded (rule 3: dated from the record date)."""
        proto = await self.active(plant_id)
        if proto is None:
            return
        starts = dict(proto.data.get("plan_starts") or {})
        if starts.get(ref) == starts_on.isoformat():
            return
        starts[ref] = starts_on.isoformat()
        proto.data["plan_starts"] = starts
        await self.s.save(proto)

    async def _start_of(self, plant_id: PlantId, ref: str, fallback: date) -> date:
        """The date the plan was staged with, else the one worked out now (a plan staged by an older version)."""
        for proto in reversed(
            await self.s.protocols(plant_id=plant_id, kind=ProtocolKind.recovery)
        ):
            kept = (proto.data.get("plan_starts") or {}).get(ref)
            if kept is not None:
                return date.fromisoformat(kept)
        return fallback

    async def on_plan_recorded(self, event: ev.PlanRecordedEvent) -> None:
        if event.plan_kind is PlanKind.staged:
            return
        entry = next(
            (e for e in await self.d.health.plans(event.plant_id) if e.id == event.health_log_id),
            None,
        )
        if entry is None or entry.payload is None:
            return
        plan = self._plan_of(entry.plan_kind, entry.payload)
        plant = await self.d.inventory.plant(event.plant_id)
        if plan is None or plant.archived_at is not None:
            return
        diagnosis = await self.d.health.open_diagnosis(event.plant_id)
        await self.stage_plan(
            plant,
            stages_of(plan),
            await self.d.local(entry.happened_at),
            f"plan:{entry.id}",
            f"care:plan:{entry.id}",
            diagnosis.content.issue_key if diagnosis else None,
        )

    @staticmethod
    def _plan_of(kind: PlanKind | None, payload: Any) -> StagedPlan | None:
        if kind is PlanKind.second_opinion:
            return SecondOpinion.model_validate(payload).revised_plan
        return StagedPlan.model_validate(payload)

    @staticmethod
    def _stressed(plant: Plant, content: DiagnosisContent) -> bool:
        """A diagnosis stages its plan for a plant that is not healthy or whose diagnosis says so (rule 3)."""
        return plant.status is not PlantStatus.healthy or content.suggested_status in (
            PlantStatus.stressed,
            PlantStatus.critical,
        )

    async def on_diagnosis(self, plant: Plant, diagnosis_id: DiagnosisId) -> None:
        diagnosis = next(
            (x for x in await self.d.health.diagnoses(plant.id) if x.id == diagnosis_id), None
        )
        if diagnosis is None:
            return
        content = diagnosis.content
        if not self._stressed(plant, content):
            return
        stages = stages_of(content.staged_plan) if content.staged_plan else derive_stages(content)
        await self.stage_plan(
            plant,
            stages,
            await self.d.local(diagnosis.recorded_at),
            f"diagnosis:{diagnosis.id}",
            f"care:diag:{diagnosis.id}",
            content.issue_key,
        )

    async def current_plan(self, plant_id: PlantId, lang: Language = EN) -> PlanView | None:
        plant = await self.d.inventory.plant(plant_id)
        episode = await self.active(plant_id)
        entries = [
            e
            for e in await self.d.health.plans(
                plant_id, kinds=(PlanKind.rescue, PlanKind.second_opinion)
            )
            if (
                episode is None or e.recorded_at >= episode.started_at
            )  # a closed episode's plan is not this one's
            and e.payload is not None
            and (plan := self._plan_of(e.plan_kind, e.payload)) is not None
            and plan.stages
        ]
        diagnosis = await self.d.health.open_diagnosis(plant_id)
        issue = diagnosis.content.issue_key if diagnosis else None
        newer = (
            diagnosis is not None
            and bool(entries)
            and diagnosis.recorded_at >= entries[0].recorded_at
            and self._stressed(plant, diagnosis.content)
        )  # a later diagnosis replaced the rescue steps (stage_plan), so its steps are the ones to tap
        if entries and not newer:
            e = entries[0]
            plan = self._plan_of(e.plan_kind, e.payload)
            assert plan is not None and e.plan_kind is not None
            return await self._view(
                plant, e.plan_kind, stages_of(plan), plan.standing_instructions,
                await self._start_of(plant_id, f"plan:{e.id}", await self.d.local(e.happened_at)),
                f"plan:{e.id}", e.id, e.diagnosis_id, issue, lang,
            )  # fmt: skip
        if diagnosis is None or (episode is None and not newer):
            return None
        content = diagnosis.content
        stages = stages_of(content.staged_plan) if content.staged_plan else derive_stages(content)
        ref = f"diagnosis:{diagnosis.id}"
        return await self._view(
            plant, PlanKind.staged, stages,
            content.staged_plan.standing_instructions if content.staged_plan else None,
            await self._start_of(plant_id, ref, await self.d.local(diagnosis.recorded_at)),
            ref, None, diagnosis.id, issue, lang,
        )  # fmt: skip

    async def _view(
        self,
        plant: Plant,
        plan_kind: PlanKind,
        stages: list[Stage],
        instructions: str | None,
        starts_on: date,
        ref: str,
        log_id: int | None,
        diagnosis_id: DiagnosisId | None,
        issue: IssueKey | None,
        lang: Language,
    ) -> PlanView:
        episode = await self.episode(plant.id)
        hold_until = episode.hold_in_place_until if episode else starts_on
        ctx = await self._context(plant.id, issue)
        advice = await self.d.engine.guarded_advice(plant.id, lang=lang)
        open_by_index = {
            (o.payload or {}).get("index"): o.id
            for o in await self.d.tasks.open_for_plant(plant.id)
            if o.source_ref == ref
        }
        rows: list[tuple[Stage, bool, str | None, str | None]] = []
        for st in stages:
            out = self._decide(st, ctx, hold_until, starts_on)
            held, key = out.held, out.key or st.own  # key: the wording care wrote, else the model's
            if st.action is DiagnosisAction.water and advice.action is not DecisionAction.water:
                held = True
                # a bark plant's check looks at the bark; soil and unknown keep the soil wording
                key = (
                    "plan.water_held.bark"
                    if plant.medium is GrowingMedium.bark
                    else "plan.water_held"
                )
            elif st.action in FEED_ACTIONS and advice.feed.value == "held":
                held, key = True, "plan.feed_held"
            elif st.action is DiagnosisAction.feed and advice.feed.value == "half":
                key = "plan.feed_half"  # the guard allows feeding at half strength only
            rows.append((st, held, out.key, key))
        # model-written wording and instructions come in the reader's language (i18n.md 5 rule 6)
        model = [st.wording for st, _, _, key in rows if key is None]
        translated = iter(
            await self.d.show(lang, [*model, *([instructions] if instructions is not None else [])])
        )
        steps = []
        for st, held, reason, key in rows:
            shown = (
                CARE.t(lang, key)
                if key is not None
                else cut_at_word(next(translated), k.PLAN_TEXT_MAX)  # section 1: at most 200
            )
            steps.append(
                PlanStepView(
                    day_offset=st.day_offset,
                    due_on=starts_on + timedelta(days=st.day_offset),
                    action=st.action,
                    wording=shown,
                    observation=st.observation,
                    held=held,
                    held_reason=CARE.t(lang, reason) if reason is not None else None,
                    occurrence_id=OccurrenceId(open_by_index[st.index])
                    if st.index in open_by_index
                    else None,
                )
            )
        return PlanView(
            plant_id=plant.id,
            plan_kind=plan_kind,
            health_log_id=log_id,
            diagnosis_id=diagnosis_id,
            starts_on=starts_on,
            steps=tuple(steps),
            standing_instructions=cut_at_word(next(translated), k.PLAN_TEXT_MAX)
            if instructions is not None
            else None,
        )
