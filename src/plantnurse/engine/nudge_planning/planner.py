"""Planning (nudges.md section 7): what to send and when. The bot sends; nothing here talks to Telegram.

Every nudge is created through its idempotency key, so planning the same thing twice adds nothing.
One planning pass at a time (a lock), and one failing piece never stops the others (rule 8).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from datetime import UTC, date, datetime, time, timedelta

from plantnurse.config import DEFAULTS
from plantnurse.container import Container
from plantnurse.domain import events as ev
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    AdminNoticeKind,
    ChoreCadence,
    ClaimState,
    DecisionAction,
    DeliveryReason,
    DeliveryState,
    NudgeKind,
    NudgeState,
    NudgeSwitch,
    PlantStatus,
    TaskKind,
    TaskOrigin,
    UrgentAlertKind,
    WateringSensitivity,
)
from plantnurse.domain.errors import Conflict, NotAvailable, NotFound
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId
from plantnurse.domain.light_weather import Weather, WeatherSummary
from plantnurse.domain.nudges import (
    AdminNotices,
    CadenceQuestion,
    CareItem,
    CareMessageContent,
    ClaimQuestionContent,
    NewNudge,
    NoRecipientPayload,
    Nudge,
    OverdueTroublePayload,
    QuietWeekContent,
    UrgentAlertContent,
    UrgentAlerts,
)
from plantnurse.domain.services import Inventory, Occurrence, Plant, Tasks, Users
from plantnurse.engine import constants as engine_k
from plantnurse.engine.care_windows import care_days, reconcile_occurrences
from plantnurse.engine.care_windows import constants as cw_k
from plantnurse.engine.care_windows.cadence import Cadences, interval_days
from plantnurse.engine.care_windows.care_days import cap_intake, rides_along, start_day
from plantnurse.engine.care_windows.part import CareWindowsImpl
from plantnurse.engine.care_windows.planner import Planner as CwPlanner
from plantnurse.engine.guards.facts import Deps
from plantnurse.engine.nudge_planning import constants as k
from plantnurse.engine.nudge_planning.content import (
    Entry,
    care_message_content,
    evening_reminder_content,
)
from plantnurse.engine.nudge_planning.lapse import carried_ids, lapsing_items, sent_care_messages
from plantnurse.engine.nudge_planning.store import NudgeStoreImpl
from plantnurse.engine.nudge_planning.times import load_rules
from plantnurse.state import JsonValue

logger = logging.getLogger(__name__)

_UTC_FORMAT = "%Y%m%dT%H%M%SZ"  # an instant inside a key (nudges.md section 1)


def _healthy(plants: dict[PlantId, Plant]) -> frozenset[PlantId]:
    return frozenset(p.id for p in plants.values() if p.status is PlantStatus.healthy)


def _carries_a_question(message: Nudge) -> bool:
    return isinstance(message.content, CareMessageContent) and bool(
        message.content.cadence_questions
    )


def utc_text(instant: datetime) -> str:
    return instant.astimezone(UTC).strftime(_UTC_FORMAT)


class Planner:
    def __init__(
        self,
        container: Container,
        store: NudgeStoreImpl,
        urgent: UrgentAlerts,
        notices: AdminNotices,
    ) -> None:
        self._c = container
        self.store = store
        self._urgent = urgent
        self._notices = notices
        self.deps = Deps(container)
        self._windows = CareWindowsImpl(container)
        self._lock = asyncio.Lock()
        self._alerts: dict[PlantId, tuple[tuple[date, int, int], bool]] = {}
        self._reconciled: date | None = None
        self._just_reconciled = (
            False  # this plan() reconciled: the lapse step need not withdraw again
        )

    # -- shared reads --------------------------------------------------------------------------

    async def _plants(self) -> dict[PlantId, Plant]:
        return {p.id: p for p in await self.deps.get(Inventory).plants()}

    async def _open_items(self, plants: dict[PlantId, Plant]) -> list[Occurrence]:
        return [o for o in await self.deps.get(Tasks).open_all() if o.plant_id in plants]

    async def _recipients(self, switch: NudgeSwitch = NudgeSwitch.care_messages) -> list[MemberId]:
        return sorted(m.id for m in await self.deps.get(Users).recipients(switch))

    async def evaluation_ready(self, day: date) -> bool:
        """The engine wrote evaluation_completed for `day`: the morning run began and every active plant
        was covered (checking `DecisionStore.all_covered` again would recompute every plant's input
        hash on every event, and a plant created later is evaluated at once)."""
        key = f"{engine_k.COMPLETED_KEY_PREFIX}{day.isoformat()}"
        async with self._c.db.session() as session:
            return await self._c.state_for(k.PACKAGE).get(session, key) is not None

    async def _entries(
        self, day: date, items: Iterable[Occurrence], plants: dict[PlantId, Plant]
    ) -> list[Entry]:
        inventory = self.deps.get(Inventory)
        alert_plants = {
            p
            for n in await self.store.open_alerts(day)
            if isinstance(n.content, UrgentAlertContent)
            for p in n.content.plant_ids
        }
        guarded: dict[PlantId, bool] = {}
        outdoor: dict[int, bool] = {}
        out: list[Entry] = []
        for occ in items:
            plant = plants[occ.plant_id]
            if plant.id not in guarded:
                guarded[plant.id] = plant.id in alert_plants or await self._guarded_alert(
                    plant, day
                )
            room = plant.placement.room_id if plant.placement is not None else None
            if room is not None and int(room) not in outdoor:
                outdoor[int(room)] = (await inventory.room(room)).outdoor is not None
            out.append(
                Entry(
                    item=CareItem(
                        occurrence_id=occ.id,
                        plant_id=occ.plant_id,
                        room_id=room,
                        kind=occ.kind,
                        origin=occ.origin,
                        must_do=occ.is_must_do(day),
                        alert=guarded[plant.id],
                        care_state_revision=plant.care_state_revision,
                    ),
                    status=plant.status,
                    outdoor=room is not None and outdoor[int(room)],
                    latest_on=occ.latest_on,
                )
            )
        return out

    async def _guarded_alert(self, plant: Plant, day: date) -> bool:
        """Whether guarded advice says "alert" now; one call per plant revision and day (it is
        costly, and the bot reads the plant's state again when it renders)."""
        engine = self.deps.opt(Engine)
        if engine is None:
            return False
        plant_id = plant.id
        stamp = (day, plant.revision, plant.care_state_revision)
        cached = self._alerts.get(plant_id)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        try:
            alert = (await engine.guarded_advice(plant_id)).action is DecisionAction.alert
            self._alerts[plant_id] = (stamp, alert)
            return alert
        except Exception as exc:  # a plant whose advice fails is listed like any other
            logger.error(
                "guarded advice failed",
                extra={"plant_id": int(plant_id), "error_type": type(exc).__name__},
            )
            return False

    # -- orchestration -------------------------------------------------------------------------

    async def _isolated(self, step: Callable[[datetime], Awaitable[None]], now: datetime) -> None:
        try:
            await step(now)
        except Exception as exc:  # one failing piece never stops the others
            logger.error(
                "planning step failed",
                extra={"step": getattr(step, "__name__", "step"), "error_type": type(exc).__name__},
            )

    async def plan(self, *, reconcile: bool = False) -> None:
        """Care message and escalation for today; `reconcile` first when the job or evaluation
        completion asks, so planning never depends on the order of events (engine.md section 4)."""
        async with self._lock:
            now = self._c.clock.now()
            if reconcile:
                day = (await load_rules(self._c)).date_of(now)
                # The job and the completion event both ask: once the evaluation is complete, the
                # second ask for the same date finds nothing left to do (reconcile is idempotent,
                # but not cheap).
                if self._reconciled != day:
                    await reconcile_occurrences(self._c, day)
                    self._just_reconciled = True
                    if await self.evaluation_ready(day):
                        self._reconciled = day
            try:
                await self._isolated(self.plan_care_message, now)
                await self._isolated(self.escalate, now)
            finally:
                self._just_reconciled = False

    # -- care message --------------------------------------------------------------------------

    async def _report(self) -> tuple[str, str] | None:
        advisor = self.deps.opt(CareAdvisor)
        notice = await advisor.report_ready() if advisor is not None else None
        return None if notice is None else (notice.month, notice.line)

    async def _weather(self, day: date) -> WeatherSummary | None:
        weather = self.deps.opt(Weather)
        if weather is None:
            return None
        try:
            return await weather.summary(day)
        except NotAvailable:
            return None

    async def _drought_waterings(
        self, items: list[Occurrence], plants: dict[PlantId, Plant]
    ) -> frozenset[OccurrenceId]:
        drought = {
            p.id
            for p in plants.values()
            if await self._windows.sensitivity_of(p) is WateringSensitivity.drought_tolerant
        }
        return frozenset(o.id for o in items if o.plant_id in drought and o.kind is TaskKind.water)

    async def plan_care_message(self, now: datetime) -> None:
        rules = await load_rules(self._c)
        day = rules.date_of(now)
        if now >= rules.cutoff(day):
            return
        existing = await self.store.by_key(k.care_message_key(day))
        if existing is not None and existing.state is not NudgeState.planned:
            return  # released or cancelled: that day's care message is settled
        if not await self.evaluation_ready(day):
            return
        plants = await self._plants()
        open_items = await self._lapse(day, plants, await self._open_items(plants))
        preferred = rules.settings.preferred_care_days
        drought = await self._drought_waterings(open_items, plants)
        carried = await self._carried(day, open_items)
        is_day = bool(carried) or bool(
            care_days(
                open_items,
                preferred,
                day,
                1,
                drought_waterings=drought,
                healthy_plants=_healthy(plants),
                zone=rules.zone,
            )
        )
        due = {o.id: o for o in await self.deps.get(Tasks).due_on(day) if o.plant_id in plants}
        due.update({o.id: o for o in carried})
        due = {o.id: o for o in cap_intake(due.values(), cw_k.INTAKE_PER_MESSAGE)}
        recipients = await self._recipients()
        if not is_day or not due:
            if existing is not None:
                await self.store.cancel(existing.id, DeliveryReason.nothing_open)
            return
        release_at = rules.quiet_end_after(max(rules.care_round(day), now))
        if release_at >= rules.cutoff(day):
            return
        content = care_message_content(
            day,
            await self._entries(day, [due[i] for i in sorted(due)], plants),
            weather=await self._weather(day),
            report=await self._report(),
            cadence_questions=await self._cadence_questions(plants),
        )
        if existing is None:
            if not recipients:
                return  # nobody to tell: the admin notice flow takes over (section 7.6)
            await self.store.create(
                NewNudge(
                    kind=NudgeKind.care_message,
                    local_date=day,
                    idempotency_key=k.care_message_key(day),
                    plant_id=None,
                    content=content,
                    release_at=release_at,
                    recipients=tuple(recipients),
                )
            )
        else:
            keep = existing.release_at if existing.release_at <= now else release_at
            await self.store.revise(
                existing.id, content=content, release_at=keep, recipients=tuple(recipients)
            )

    # -- lapse (care-rules.md 7.11) ---------------------------------------------------------------

    async def _lapse(
        self, day: date, plants: dict[PlantId, Plant], open_items: list[Occurrence]
    ) -> list[Occurrence]:
        """Lapse the items left in 3 delivered care messages; the open items that remain."""
        cadences = Cadences(self._c)
        cut_over = await cadences.ensure_lapse_since(day)
        if (
            not self._just_reconciled
            and await CwPlanner(self._c, self._windows).withdraw_inapplicable()
        ):
            open_items = await self._open_items(plants)  # before any of them can lapse
        await self._mark_asked(cut_over)
        lapsing = await lapsing_items(
            self.store, self.deps.opt(CareAdvisor), open_items, day, cut_over
        )
        for occ in lapsing:
            try:
                await self._lapse_one(occ, day, plants)
            except Conflict:  # resolved meanwhile: nothing to lapse
                continue
        return await self._open_items(plants) if lapsing else open_items

    async def _lapse_one(self, occ: Occurrence, day: date, plants: dict[PlantId, Plant]) -> None:
        tasks = self.deps.get(Tasks)
        if occ.kind in (TaskKind.intake_question, TaskKind.photo_request, TaskKind.seasonal_advice):
            # the fact is asked again after the usual gap (ensure_intake); a risk photo comes monthly
            await tasks.supersede(SYSTEM, occ.id)
            return
        cadences = Cadences(self._c)
        recurrence = occ.origin is TaskOrigin.recurrence
        if occ.kind is TaskKind.risk_fix:
            due = day + timedelta(days=cw_k.RISK_FIX_LAPSE_DAYS)
        else:  # the pest watch is no chore a member sets: its interval is the normal one
            cadence = (
                await cadences.get(occ.plant_id, occ.kind) if recurrence else ChoreCadence.normal
            )
            due = day + timedelta(days=interval_days(occ.kind, cadence))
        if recurrence and not await cadences.chosen(occ.plant_id, occ.kind):
            # a question that was delivered and never answered waits again; first, so a crash before
            # the re-date cannot lose it (the next planning lapses the item again); the watch asks none
            await cadences.add_pending(occ.plant_id, occ.kind, day)
        # a recurrence chore is re-dated only where its kind applies on that day, else superseded
        await CwPlanner(self._c, self._windows).move_item(occ, plants[occ.plant_id], due)

    async def _mark_asked(self, cut_over: date) -> None:
        """A pending cadence question a delivered care message carried is asked: never again."""
        cadences = Cadences(self._c)
        pending = await cadences.pending()
        if not pending:
            return
        sent = [
            m.content
            for m in await sent_care_messages(
                self.store, max(cut_over, min(pending.values())), _carries_a_question
            )
            if isinstance(m.content, CareMessageContent)
        ]
        for (plant_id, kind), since in pending.items():
            asked = any(
                q.plant_id == plant_id and q.kind is kind
                for c in sent
                if c.local_date >= since
                for q in c.cadence_questions
            )
            if asked:
                await cadences.mark_asked(plant_id, kind)

    async def _cadence_questions(self, plants: dict[PlantId, Plant]) -> list[CadenceQuestion]:
        """The waiting questions of active plants, oldest first, at most CADENCE_QUESTIONS_PER_MESSAGE."""
        waiting = sorted(
            (since, plant_id, kind)
            for (plant_id, kind), since in (await Cadences(self._c).pending()).items()
            if plant_id in plants
        )
        return [
            CadenceQuestion(plant_id=p, kind=kind)
            for _, p, kind in waiting[: cw_k.CADENCE_QUESTIONS_PER_MESSAGE]
        ]

    async def _carried(self, day: date, open_items: list[Occurrence]) -> list[Occurrence]:
        """Items of yesterday's care message that the cut-off cancelled and that are still open."""
        ids = await carried_ids(self.store, day)
        return [o for o in open_items if o.id in ids]

    # -- evening reminder ----------------------------------------------------------------------

    async def evening_reminder(self, now: datetime) -> None:
        rules = await load_rules(self._c)
        day = rules.date_of(now)
        release_at = rules.quiet_end_after(max(rules.evening(day), now))
        if release_at >= rules.cutoff(day):
            return
        plants = await self._plants()
        # a healthy plant's overdue item is reminded on its start day only, and an item that rides
        # along never (care-rules.md 7.5, Q16, final QA round)
        healthy = _healthy(plants)
        must = [
            o
            for o in await self._open_items(plants)
            if o.is_must_do(day)
            and not rides_along(o)
            and (o.plant_id not in healthy or day == start_day(o, rules.zone))
        ]
        if not must:
            return
        recent: set[MemberId] = set()
        care = await self.store.by_key(k.care_message_key(day))
        if care is not None and care.state is NudgeState.released:
            for d in await self.store.deliveries(care.id):
                at = {
                    DeliveryState.sent: d.sent_at,
                    DeliveryState.uncertain: d.last_attempt_at,
                }.get(d.state)
                if at is not None and release_at - at < DEFAULTS.reminder_gap:
                    recent.add(d.member_id)
        recipients = [m for m in await self._recipients() if m not in recent]
        if not recipients:
            return
        content = evening_reminder_content(day, await self._entries(day, must, plants))
        await self.store.create(
            NewNudge(
                kind=NudgeKind.evening_reminder,
                local_date=day,
                idempotency_key=k.evening_reminder_key(day),
                plant_id=None,
                content=content,
                release_at=release_at,
                recipients=tuple(recipients),
            )
        )

    # -- escalation ----------------------------------------------------------------------------

    async def escalate(self, now: datetime) -> None:
        """A stressed or critical plant's item two days past its original latest day: one urgent
        alert per occurrence (the key). Snoozes never move original_latest_on."""
        day = (await load_rules(self._c)).date_of(now)
        plants = await self._plants()
        for occ in await self._open_items(plants):
            plant = plants[occ.plant_id]
            if plant.status not in k.TROUBLE_STATUSES or occ.kind in k.NO_ESCALATION_KINDS:
                continue
            if day - occ.original_latest_on < DEFAULTS.escalate_after:
                continue
            key = k.overdue_trouble_key(occ.id)
            if await self.store.by_key(f"urgent_alert:{key}") is not None:
                continue
            try:
                await self._urgent.raise_alert(
                    key,
                    UrgentAlertKind.overdue_trouble,
                    (plant.id,),
                    OverdueTroublePayload(
                        occurrence_id=occ.id,
                        task_kind=occ.kind,
                        original_latest_on=occ.original_latest_on,
                        status=plant.status,
                    ),
                )
            except Exception as exc:  # one failing alert never stops the others (nudges.md 7.8)
                logger.error(
                    "overdue alert failed",
                    extra={"occurrence_id": int(occ.id), "error_type": type(exc).__name__},
                )

    # -- quiet week ----------------------------------------------------------------------------

    async def quiet_week(self, now: datetime) -> None:
        rules = await load_rules(self._c)
        day = rules.date_of(now)
        if not rules.settings.quiet_week_note_on or not await self.evaluation_ready(day):
            return
        release_at = rules.quiet_end_after(max(rules.care_round(day), now))
        if release_at >= rules.cutoff(day):
            return
        plants = await self._plants()
        if any(o.latest_on < day for o in await self._open_items(plants)):
            return  # overdue items are never reported as "all good"
        care = await self.store.by_key(k.care_message_key(day))
        getting_care: set[MemberId] = set()
        if care is not None and care.state is not NudgeState.cancelled:
            getting_care = {
                d.member_id
                for d in await self.store.deliveries(care.id)
                if d.state is not DeliveryState.skipped
            }
        upcoming = None
        for member in await self.deps.get(Users).recipients(NudgeSwitch.care_messages):
            if member.id in getting_care:
                continue
            last = await self.store.last_message_at(member.id)
            since = rules.date_of(last if last is not None else member.joined_at)
            if (day - since).days < DEFAULTS.quiet_week_days + 1:
                continue
            if upcoming is None:
                upcoming = await self.deps.get(Engine).upcoming(day)
            await self.store.create(
                NewNudge(
                    kind=NudgeKind.quiet_week_note,
                    local_date=day,
                    idempotency_key=k.quiet_week_key(day, int(member.id)),
                    plant_id=None,
                    content=QuietWeekContent(
                        local_date=day,
                        next_care_day=upcoming.next_care_day,
                        plant_count=upcoming.next_care_day_plant_count,
                    ),
                    release_at=release_at,
                    recipients=(member.id,),
                )
            )

    # -- claim question ------------------------------------------------------------------------

    async def on_claim_expired(self, event: ev.ClaimExpiredEvent) -> None:
        rules = await load_rules(self._c)
        users, tasks = self.deps.get(Users), self.deps.get(Tasks)
        for expired in event.expired:
            if not await users.is_eligible(expired.member_id, NudgeSwitch.care_messages):
                continue
            try:
                occ = await tasks.get(expired.occurrence_id)
            except NotFound:
                continue
            claim = occ.claim
            if claim is None or claim.member_id != expired.member_id:
                continue
            if claim.state is not ClaimState.expired_unconfirmed:
                continue
            at = claim.expires_at
            day = rules.date_of(at)
            release_at = (
                at if not rules.in_quiet(at) and at < rules.cutoff(day) else rules.next_morning(at)
            )
            await self.store.create(
                NewNudge(
                    kind=NudgeKind.claim_question,
                    local_date=day,
                    idempotency_key=k.claim_question_key(int(occ.id), utc_text(claim.claimed_at)),
                    plant_id=occ.plant_id,
                    content=ClaimQuestionContent(
                        occurrence_id=occ.id,
                        plant_id=occ.plant_id,
                        member_id=expired.member_id,
                        task_kind=occ.kind,
                        claimed_at=claim.claimed_at,
                        expired_at=at,
                    ),
                    release_at=release_at,
                    recipients=(expired.member_id,),
                )
            )

    # -- nobody to tell ------------------------------------------------------------------------

    async def check_no_recipient(self, now: datetime, *, at: datetime | None = None) -> None:
        """Keep the clock of an empty recipient list; notice the admin once an item has gone 48 hours
        with no one to tell. `at` is the instant a change happened (an event's time)."""
        handle = self._c.state_for(k.PACKAGE)
        async with self._c.db.session() as session:
            stored = await handle.get(session, k.NO_RECIPIENT_STATE_KEY)
        marked = stored.get("since") if isinstance(stored, dict) else None
        if await self._recipients():
            if marked is not None:
                await self._write_since(None)
            return
        since_list = datetime.fromisoformat(marked) if isinstance(marked, str) else (at or now)
        if marked is None:
            await self._write_since(since_list.astimezone(UTC).isoformat())
        rules = await load_rules(self._c)
        day = rules.date_of(now)
        plants = await self._plants()
        for occ in await self._open_items(plants):
            if not occ.is_must_do(day):
                continue
            since = max(rules.local(occ.latest_on, time(0, 0)), since_list).replace(microsecond=0)
            if now < since + DEFAULTS.no_recipient_notice_after:
                continue
            await self._notices.notice(
                k.no_recipient_key(int(occ.id), utc_text(since)),
                AdminNoticeKind.no_recipient,
                NoRecipientPayload(
                    occurrence_id=occ.id, plant_id=occ.plant_id, task_kind=occ.kind, since=since
                ),
            )

    async def _write_since(self, since: JsonValue) -> None:
        async with self._c.db.transaction() as session:
            await self._c.state_for(k.PACKAGE).set(
                session, k.NO_RECIPIENT_STATE_KEY, {"since": since}
            )

    async def on_member_gone(self, event: ev.MemberRemovedEvent) -> None:
        await self.store.skip_member(event.member_id)
        await self.check_no_recipient(self._c.clock.now(), at=event.occurred_at)

    async def on_switches_changed(self, event: ev.SwitchesChangedEvent) -> None:
        await self.check_no_recipient(self._c.clock.now(), at=event.occurred_at)
        await self._add_urgent_recipients()
        await self.plan()

    async def _add_urgent_recipients(self) -> None:
        """A member who turned urgent alerts on gets a copy of an alert still planned (nudges.md 1.3)."""
        now = self._c.clock.now()
        day = (await load_rules(self._c)).date_of(now)
        recipients = tuple(await self._recipients(NudgeSwitch.urgent_alerts))
        for local_date in (
            day - timedelta(days=1),
            day,
        ):  # an alert held over midnight keeps its date
            for nudge in await self.store.nudges_on(local_date, NudgeKind.urgent_alert):
                if nudge.state is not NudgeState.planned:
                    continue
                try:
                    await self.store.revise(
                        nudge.id,
                        content=nudge.content,
                        release_at=nudge.release_at,
                        recipients=recipients,
                    )
                except Conflict:  # released meanwhile: no copy after release
                    continue

    # -- claims job hints ----------------------------------------------------------------------

    async def next_claim_expiry(self, now: datetime) -> datetime | None:
        later = [
            o.claim.expires_at
            for o in await self.deps.get(Tasks).open_all()
            if o.claim is not None
            and o.claim.state is ClaimState.active
            and o.claim.expires_at > now
        ]
        return min(later) if later else None

    async def expire_claims(self, now: datetime) -> None:
        await self.deps.get(Tasks).expire_claims(now)
