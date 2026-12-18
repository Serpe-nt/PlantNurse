"""Triage: severity list, symptoms, a reading, an optional photo, diagnosis and its card (brief step 5)."""

from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Any

from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from plantnurse.bot.plants.callbacks import (
    CancelFollowCb,
    RescueCb,
    TriCb,
    TriReadCb,
    TriSymCb,
)
from plantnurse.bot.plants.common import (
    FlowStore,
    PhotoFetchFailed,
    clear_flow,
    fetch_file,
    make_router,
    message_id_of,
    op_id,
    photo_failure_line,
    photo_op_id,
    photo_part,
    shown,
)
from plantnurse.bot.plants.constants import DIAGNOSIS_MAX_PHOTOS, SEVERITY_PAGE
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.readings import reading_buttons
from plantnurse.bot.plants.states import TriageStates
from plantnurse.bot.ui.albums import AlbumCollector
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.copy import COPY as UI
from plantnurse.bot.ui.copy import action_word, status_word
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import SendState, TelegramOut
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import MESSAGE_LIMIT, esc, rendered_length
from plantnurse.bot.ui.theme import STATUS_MARK
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import DiagnosisResult, DiagnosisUnavailable
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    PlantParams,
    Screen,
    ScreenContext,
    TriageParams,
    View,
)
from plantnurse.domain.care_advisor import PlanView, RecoveryEpisode
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import (
    DecisionAction,
    DiagnosisAction,
    FeedAdvice,
    GrowingMedium,
    Language,
    PhotoSource,
    PlanKind,
    PlantStatus,
    RescueState,
    SymptomKind,
    TaskKind,
)
from plantnurse.domain.errors import AIError, NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.domain.services import (
    DiagnosisContent,
    Plant,
    ReadingInput,
)
from plantnurse.i18n import fmt_date

logger = logging.getLogger(__name__)
GROUP = "TriageStates"
_PHOTO_LOCKS: dict[int, asyncio.Lock] = {}  # one per chat; a household has a handful
FEEDS = (DiagnosisAction.feed, DiagnosisAction.feed_half_strength)


def _symptom_label(lang: Language, kind: SymptomKind) -> str:
    return COPY.t(lang, f"symptom.{kind.value}")


def _cancel(lang: Language) -> tuple[Button, ...]:
    return (Button(label=UI.t(lang, "nav.cancel"), callback_data=TriCb(act="cancel").pack()),)


class TriageScreen(Screen[TriageParams]):
    name = "triage"
    code = "pt"
    params_model = TriageParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: TriageParams) -> View:
        lang = ctx.lang
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        tri: dict[str, Any] = data.get("tri") or {}
        plant_id = params.plant_id or (tri.get("plant_id") if step is not None else None)
        if plant_id is None:
            return await self._list(ctx, data.get("tri_page", 0))
        plant = await ctx.deps.inventory.plant(plant_id)
        head = COPY.t(lang, "tri.head", name=esc(plant.nickname))
        if plant.archived_at is not None:  # nothing to look into, and no AI call for it
            return View(text=f"{head}\n{COPY.t(lang, 'line.archived')}")
        if step is None and tri.get("finished") and tri.get("plant_id") == int(plant.id):
            step = "done"
        elif step is None or tri.get("plant_id") != int(plant.id):
            step, tri = "symptoms", {"plant_id": int(plant.id), "symptoms": [], "photo_ids": []}
        if step == "symptoms":
            return self._symptoms(lang, plant, head, tri)
        if step == "reading":
            return await self._reading(ctx, plant, head)
        if step == "photo":
            return self._photo(lang, plant, head, tri)
        if step == "busy":
            return View(text=f"{head}\n{COPY.t(lang, 'tri.busy')}", rows=(_cancel(lang),))
        return self._done(lang, plant, head, tri)

    async def _list(self, ctx: ScreenContext, page_no: int) -> View:
        plants = await ctx.deps.inventory.plants()
        ordered = sorted(
            plants, key=lambda p: (-list(PlantStatus).index(p.status), p.nickname, p.id)
        )
        lang = ctx.lang
        page = paginate(ordered, page_no, SEVERITY_PAGE)
        rows: list[tuple[Button, ...]] = [
            (
                Button(
                    label=f"{STATUS_MARK[p.status]} {p.nickname} · {status_word(lang, p.status)}",
                    callback_data=TriCb(act="plant", plant_id=p.id).pack(),
                ),
            )
            for p in page.items
        ]
        nav_row = page_row(page, lambda n: TriCb(act="page", page=n).pack(), lang)
        if nav_row:
            rows.append(nav_row)
        text = COPY.t(lang, "tri.list")
        if not plants:
            text = COPY.t(lang, "tri.list_empty")
        return View(text=text, rows=tuple(rows))

    @staticmethod
    def _symptoms(lang: Language, plant: Plant, head: str, tri: dict[str, Any]) -> View:
        chosen = set(tri.get("symptoms", []))
        buttons = [
            Button(
                label=f"{'✅ ' if kind.value in chosen else ''}{_symptom_label(lang, kind)}",
                callback_data=TriSymCb(plant_id=plant.id, symptom=kind).pack(),
            )
            for kind in SymptomKind
        ]
        rows = [tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2)]
        rows.append(
            (
                Button(
                    label=UI.t(lang, "nav.next"),
                    intent=ButtonIntent.main,
                    callback_data=TriCb(act="go", plant_id=plant.id).pack(),
                ),
            )
        )
        rows.append(_cancel(lang))
        return View(text=f"{head}\n{COPY.t(lang, 'tri.symptoms')}", rows=tuple(rows))

    async def _reading(self, ctx: ScreenContext, plant: Plant, head: str) -> View:
        lang = ctx.lang
        wording = await ctx.deps.care_advisor.check_wording(plant.id, lang=lang)
        if wording is None:
            return View(
                text=f"{head}\n{COPY.t(lang, 'line.not_checked')}",
                rows=(_skip(plant, COPY.t(lang, "tri.continue")), _cancel(lang)),
            )
        rev = plant.care_state_revision
        lines = [
            head,
            COPY.t(lang, "tri.soil_helps"),
            esc(wording.question),
            esc(wording.method_hint),
        ]
        rows = (
            reading_buttons(
                wording,
                lambda level: TriReadCb(plant_id=plant.id, level=level, rev=rev).pack(),
            ),
            _skip(plant, COPY.t(lang, "tri.cannot_check")),
            _cancel(lang),
        )
        return View(text="\n".join(lines), rows=rows)

    @staticmethod
    def _photo(lang: Language, plant: Plant, head: str, tri: dict[str, Any]) -> View:
        count = len(tri.get("photo_ids", []))
        lines = [head, COPY.t(lang, "tri.photo")]
        if count:
            lines.append(COPY.t(lang, "tri.attached", count=count))
        return View(
            text="\n".join(lines),
            rows=(
                (
                    Button(
                        label=COPY.t(lang, "tri.diagnose_now"),
                        intent=ButtonIntent.main,
                        callback_data=TriCb(act="diag", plant_id=plant.id).pack(),
                    ),
                ),
                _cancel(lang),
            ),
        )

    def _done(self, lang: Language, plant: Plant, head: str, tri: dict[str, Any]) -> View:
        reg = _registry(self._c)
        if tri.get("unavailable"):
            lines = [
                head,
                COPY.t(lang, "tri.card_failed" if tri.get("card_failed") else "tri.unavailable"),
            ]
            rows = (
                (
                    Button(
                        label=COPY.t(lang, "tri.try_again"),
                        callback_data=TriCb(act="diag", plant_id=plant.id).pack(),
                    ),
                ),
                (screen_button(reg, COPY.t(lang, "tri.check_soil"), "check_soil", _check(plant)),),
                _cancel(lang),
            )
            return View(text="\n".join(lines), rows=rows)
        return View(
            text=f"{head}\n{COPY.t(lang, 'tri.done', name=esc(plant.nickname))}",
            rows=(
                (
                    screen_button(
                        reg,
                        COPY.t(lang, "tri.open_plant"),
                        "plant_card",
                        PlantParams(plant_id=plant.id),
                    ),
                ),
                (
                    Button(
                        label=COPY.t(lang, "tri.another"), callback_data=TriCb(act="list").pack()
                    ),
                ),
            ),
        )


def _registry(container: Container) -> Any:
    from plantnurse.bot.registry import registry_of

    return registry_of(container)


def _check(plant: Plant) -> Any:
    from plantnurse.domain.bot_framework import CheckSoilParams

    return CheckSoilParams(plant_id=plant.id)


def _skip(plant: Plant, label: str = "Continue") -> tuple[Button, ...]:
    return (Button(label=label, callback_data=TriCb(act="skip", plant_id=plant.id).pack()),)


# -- the diagnosis card -------------------------------------------------------------------------------


def action_line(
    item_action: DiagnosisAction,
    wording: str,
    advice: GuardedAdvice,
    lang: Language = Language.en,
    medium: GrowingMedium | None = None,
) -> str:
    """One thing to do now, passed through the guarded advice: a held action never reads as an instruction."""
    if item_action is DiagnosisAction.water and advice.action is not DecisionAction.water:
        return action_word(lang, advice.action, medium)
    if item_action in FEEDS and advice.feed is FeedAdvice.held:
        return COPY.t(lang, "line.held_feed")
    if item_action is DiagnosisAction.feed and advice.feed is FeedAdvice.half:
        return COPY.t(
            lang, "line.half_feed"
        )  # care-rules 4.10: the amount shown is the guarded one
    return esc(wording)


def split_text(blocks: list[str], limit: int = MESSAGE_LIMIT) -> list[str]:
    """Pack blocks into messages by rendered length; an over-long block is split at spaces, never cut."""
    pieces: list[str] = []
    for block in blocks:
        if rendered_length(block) <= limit:
            pieces.append(block)
            continue
        current = ""
        for word in block.split(" "):
            candidate = f"{current} {word}" if current else word
            if current and rendered_length(candidate) > limit:
                pieces.append(current)
                current = word
            else:
                current = candidate
        if current:
            pieces.append(current)
    messages: list[str] = []
    for piece in pieces:
        if messages and rendered_length(f"{messages[-1]}\n{piece}") <= limit:
            messages[-1] = f"{messages[-1]}\n{piece}"
        else:
            messages.append(piece)
    return messages


async def follow_up_line(
    deps: BotDeps,
    plant_id: PlantId,
    diagnosis_id: int | None,
    content: DiagnosisContent,
    today: date,
    lang: Language = Language.en,
) -> str | None:
    """The follow-up line; content is already in the reader's language (see localized)."""
    spec = content.follow_up
    if spec is None:
        return None
    if diagnosis_id is not None:
        for occ in await deps.tasks.open_for_plant(plant_id):
            if occ.kind is TaskKind.follow_up and occ.source_ref == f"diagnosis:{diagnosis_id}":
                return COPY.t(
                    lang,
                    "card.follow_up",
                    date=fmt_date(lang, occ.due_on),
                    what=esc(spec.what_to_look_for),
                )
    due = today + timedelta(days=spec.due_in_days)
    return COPY.t(lang, "card.follow_up", date=fmt_date(lang, due), what=esc(spec.what_to_look_for))


async def localized(deps: BotDeps, lang: Language, content: DiagnosisContent) -> DiagnosisContent:
    """The model-written texts of a diagnosis in the reader's language (Translations.show, one call)."""
    if lang is Language.en:
        return content
    spec = content.follow_up
    texts = [
        content.summary,
        *(c.label for c in content.causes),
        *(c.evidence for c in content.causes),
        *(a.wording for a in content.actions),
        *content.do_not,
        *([spec.what_to_look_for] if spec is not None else []),
    ]
    got = iter(await shown(deps, lang, *texts))
    summary = next(got)
    labels = [next(got) for _ in content.causes]
    evidence = [next(got) for _ in content.causes]
    return content.model_copy(
        update={
            "summary": summary,
            "causes": tuple(
                c.model_copy(update={"label": lab, "evidence": ev})
                for c, lab, ev in zip(content.causes, labels, evidence, strict=True)
            ),
            "actions": tuple(a.model_copy(update={"wording": next(got)}) for a in content.actions),
            "do_not": tuple(next(got) for _ in content.do_not),
            "follow_up": None
            if spec is None
            else spec.model_copy(update={"what_to_look_for": next(got)}),
        }
    )


def card_blocks(
    plant: Plant,
    result: DiagnosisResult,
    advice: GuardedAdvice,
    follow_up: str | None,
    lang: Language = Language.en,
) -> list[str]:
    content = result.content
    status = content.suggested_status or plant.status
    blocks = [
        COPY.t(lang, "card.head", mark=STATUS_MARK[status], name=esc(plant.nickname)),
        esc(content.summary),
    ]
    key = "card.status" if content.suggested_status is None else "card.status_suggested"
    blocks.append(COPY.t(lang, key, status=COPY.t(lang, f"card.state.{status.value}")))
    blocks.append(COPY.t(lang, "card.sure", pct=round(result.confidence * 100)))
    if content.causes:
        blocks.append(COPY.t(lang, "card.causes"))
        blocks += [f"• {esc(c.label)}: {esc(c.evidence)}" for c in content.causes]
    if content.actions:
        blocks.append(COPY.t(lang, "card.do"))
        blocks += [
            f"• {action_line(a.action, a.wording, advice, lang, plant.medium)}"
            for a in content.actions
        ]
    if content.do_not:
        blocks.append(COPY.t(lang, "card.do_not"))
        blocks += [f"• {esc(d)}" for d in content.do_not]
    if result.superseded:  # kept as history only (ai-routes 5.3): no follow-up exists to promise
        blocks.append(COPY.t(lang, "card.not_saved"))
    elif follow_up:
        blocks.append(follow_up)
    return blocks


def card_rows(
    plant: Plant, result: DiagnosisResult, *, critical: bool, lang: Language = Language.en
) -> tuple[tuple[Button, ...], ...]:
    rows: list[tuple[Button, ...]] = []
    if result.content.follow_up is not None and result.diagnosis_id is not None:
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "card.cancel_follow"),
                    callback_data=CancelFollowCb(
                        plant_id=plant.id, diagnosis_id=int(result.diagnosis_id)
                    ).pack(),
                ),
            )
        )
    if critical:
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "card.rescue"),
                    callback_data=RescueCb(plant_id=plant.id).pack(),
                ),
            )
        )
    return tuple(rows)


async def send_card(
    out: TelegramOut,
    deps: BotDeps,
    chat_id: int,
    plant: Plant,
    result: DiagnosisResult,
    today: date,
    lang: Language,
    progress: dict[str, Any] | None = None,
) -> bool:
    """The diagnosis card: its own message(s), never the navigation screen, recorded in MessageMap.

    False when Telegram refused it (an uncertain send may have arrived, so it counts as delivered).
    `progress` is the flow's record of the parts already in the chat for this diagnosis: a retry sends
    only the rest, and the record is updated here."""
    advice = await deps.engine.guarded_advice(plant.id, lang=lang)
    result = result.model_copy(update={"content": await localized(deps, lang, result.content)})
    diagnosis_id = None if result.diagnosis_id is None else int(result.diagnosis_id)
    follow = (
        None
        if result.superseded
        else await follow_up_line(deps, plant.id, diagnosis_id, result.content, today, lang)
    )
    status = result.content.suggested_status or plant.status
    messages = split_text(card_blocks(plant, result, advice, follow, lang))
    rows = card_rows(plant, result, critical=status is PlantStatus.critical, lang=lang)
    done = 0
    if (
        progress is not None
        and diagnosis_id is not None
        and progress.get("diagnosis") == diagnosis_id
    ):
        done = min(
            int(progress.get("parts", 0)), len(messages) - 1
        )  # the last part carries the buttons
    for index, text in enumerate(messages):
        if index < done:
            continue
        last = index == len(messages) - 1
        sent = await out.send(chat_id, View(text=text, rows=rows if last else ()))
        if sent.state is SendState.failed:
            if progress is not None:
                progress.update(diagnosis=diagnosis_id, parts=index)
            return False
        if sent.message_id is not None:
            await deps.message_map.record(chat_id, sent.message_id, plant.id)
    if progress is not None:
        progress.clear()
    return True


def plan_view_blocks(
    plan: PlanView, head: str, today: date, lang: Language = Language.en
) -> list[str]:
    """The plan as the care advisor guards it now: a held step is marked on hold, never an instruction.

    The plan came from current_plan(lang=...), so its wording is already in the reader's language.
    """
    blocks = [head]
    for step in plan.steps:
        if step.due_on == today:
            day = COPY.t(lang, "plan.today")
        elif step.due_on - timedelta(days=step.day_offset) == today:  # a plan made today: "Day N"
            day = COPY.t(lang, "plan.day", n=step.day_offset)
        else:  # an older plan: a day count from its start would read as due today or soon
            day = fmt_date(lang, step.due_on)
        if step.held:
            what = COPY.t(lang, f"diag.{step.action.value}")
            reason = esc(step.held_reason or step.wording)
            blocks.append(COPY.t(lang, "plan.on_hold", day=day, what=what, reason=reason))
        else:
            blocks.append(COPY.t(lang, "plan.step", day=day, wording=esc(step.wording)))
    if plan.standing_instructions:
        blocks.append(esc(plan.standing_instructions))
    return blocks


async def _diagnose(
    *,
    actor: Actor,
    deps: BotDeps,
    nav: Navigator,
    out: TelegramOut,
    state: FSMContext,
    chat_id: int,
    plant: Plant,
    today: date,
    lang: Language,
) -> None:
    from plantnurse.domain.ai import DiagnosisRequest

    data = await state.get_data()
    tri: dict[str, Any] = data.get("tri") or {}
    kinds = [SymptomKind(s) for s in tri.get("symptoms", [])]
    open_kinds = {s.kind for s in await deps.health.open_symptoms(plant.id)}
    for kind in kinds:
        if kind not in open_kinds:
            await deps.health.record_symptom(actor, plant.id, kind)
    await state.set_state(TriageStates.busy)
    await nav.refresh()
    result: DiagnosisResult | DiagnosisUnavailable | None = None
    try:
        async with nav.working():
            result = await deps.intelligence.diagnose(
                DiagnosisRequest(
                    plant_id=plant.id,
                    attachment_ids=tuple(
                        AttachmentId(a) for a in tri.get("photo_ids", [])[:DIAGNOSIS_MAX_PHOTOS]
                    ),
                    symptoms=tuple(kinds),
                ),
                actor,
            )
    except AIError:
        result = None
    except (NotFound, PermissionDenied, ValidationFailed):
        # the plant or a photo went away mid-call: leave the busy step before the error line shows
        if await state.get_state() == TriageStates.busy.state:
            await state.set_state(None)
        raise
    if isinstance(result, DiagnosisResult):
        progress: dict[str, Any] = dict(tri.get("card") or {})
        delivered = await send_card(out, deps, chat_id, plant, result, today, lang, progress)
        tri["card"] = progress
        # a refused card must not read "the diagnosis is above": the diagnosis is stored, so Try again
        # serves it and sends the card once more
        tri["unavailable"] = not delivered
        tri["card_failed"] = not delivered
        if not delivered:
            logger.warning("diagnosis card not delivered plant=%s", int(plant.id))
    else:
        tri["card_failed"] = False
        tri["unavailable"] = True
    if await state.get_state() != TriageStates.busy.state:
        return  # the member cancelled meanwhile: the card is theirs, the flow is not
    # The flow is over, so the state goes: a photo sent now starts Add plant, not another triage.
    await state.update_data(tri={**tri, "finished": True})
    await state.set_state(None)
    await nav.refresh()


async def _begin(
    state: FSMContext, nav: Navigator, plant_id: PlantId, *, photo_id: int = 0
) -> dict[str, Any]:
    """The flow's data for a plant; a photo opened with the screen is attached from the start."""
    tri: dict[str, Any] = {
        "plant_id": int(plant_id),
        "symptoms": [],
        "photo_ids": [photo_id] if photo_id else [],
    }
    await state.update_data(tri=tri)
    await state.set_state(TriageStates.symptoms)
    return tri


async def _tri(state: FSMContext, nav: Navigator, plant_id: PlantId) -> dict[str, Any]:
    """The flow data for this plant, started from the open screen's params when the flow is not yet under way."""
    data = await state.get_data()
    tri: dict[str, Any] = data.get("tri") or {}
    under_way = await state.get_state() is not None or tri.get("finished")
    if under_way and tri.get("plant_id") == int(plant_id):
        return tri
    current = await nav.current()
    photo = getattr(current.params, "photo_id", None) if current and current.params else None
    return await _begin(state, nav, plant_id, photo_id=int(photo or 0))


def _plain_rows(
    markup: InlineKeyboardMarkup | None, drop_prefix: str
) -> tuple[tuple[Button, ...], ...]:
    if markup is None:
        return ()
    rows: list[tuple[Button, ...]] = []
    for row in markup.inline_keyboard:
        kept = tuple(
            Button(label=b.text, callback_data=b.callback_data)
            for b in row
            if b.callback_data and not b.callback_data.startswith(drop_prefix)
        )
        if kept:
            rows.append(kept)
    return tuple(rows)


async def _from_earlier_episode(
    deps: BotDeps, view: PlanView, episode: RecoveryEpisode | None
) -> bool:
    """A rescue or second-opinion plan of an episode that has ended is not this episode's plan.

    current_plan is episode-blind (care-advisor 6.4), so while this episode's own rescue plan has not
    arrived the latest one on record may be an old one: the bot then says "being prepared" (6.2)."""
    if (
        episode is None
        or episode.rescue is RescueState.received
        or view.plan_kind not in (PlanKind.rescue, PlanKind.second_opinion)
        or view.health_log_id is None
    ):
        return False
    mine = await deps.health.plans(
        view.plant_id, since=episode.started_at, kinds=(PlanKind.rescue, PlanKind.second_opinion)
    )
    return all(entry.id != view.health_log_id for entry in mine)


async def _archived(deps: BotDeps, plant_id: PlantId) -> bool:
    return (await deps.inventory.plant(plant_id)).archived_at is not None


def build_router() -> Any:
    router = make_router("plants_triage")

    @router.callback_query(TriCb.filter())
    async def on_step(
        query: CallbackQuery,
        callback_data: TriCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
        state: FSMContext,
    ) -> None:
        act, plant_id = callback_data.act, callback_data.plant_id
        if (
            act in ("start", "plant", "go", "skip", "diag")
            and plant_id is not None
            and await _archived(deps, plant_id)
        ):
            await nav.refresh(notice=COPY.t(ctx.lang, "line.archived"))
            return
        if act == "cancel":
            await clear_flow(state)
            await nav.back()
        elif act in ("start", "plant") and plant_id is not None:
            await _begin(state, nav, plant_id)
            await nav.open("triage", TriageParams(plant_id=plant_id))
        elif act == "page":
            await state.update_data(tri_page=callback_data.page)
            await nav.refresh()
        elif act == "list":
            await clear_flow(state)
            await nav.open("triage", TriageParams())
        elif act == "go" and plant_id is not None:
            await _tri(state, nav, plant_id)
            wording = await deps.care_advisor.check_wording(plant_id)
            await state.set_state(TriageStates.reading if wording else TriageStates.photo)
            await nav.refresh()
        elif act == "skip" and plant_id is not None:
            await _tri(state, nav, plant_id)
            await state.set_state(TriageStates.photo)
            await nav.refresh()
        elif act == "diag" and plant_id is not None:
            await _tri(state, nav, plant_id)
            plant = await deps.inventory.plant(plant_id)
            await _diagnose(
                actor=actor,
                deps=deps,
                nav=nav,
                out=out,
                state=state,
                chat_id=query.from_user.id,
                plant=plant,
                today=ctx.today,
                lang=ctx.lang,
            )
        else:
            await nav.refresh()

    @router.callback_query(TriSymCb.filter())
    async def on_symptom(
        query: CallbackQuery,
        callback_data: TriSymCb,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=COPY.t(ctx.lang, "line.archived"))
            return
        tri = await _tri(state, nav, callback_data.plant_id)
        chosen: list[str] = list(tri.get("symptoms", []))
        value = callback_data.symptom.value
        chosen = [s for s in chosen if s != value] if value in chosen else [*chosen, value]
        await state.update_data(tri={**tri, "symptoms": chosen})
        await nav.refresh()

    @router.callback_query(TriReadCb.filter())
    async def on_reading(
        query: CallbackQuery,
        callback_data: TriReadCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=COPY.t(ctx.lang, "line.archived"))
            return
        wording = await deps.care_advisor.check_wording(callback_data.plant_id)
        if wording is None:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.not_checked"))
            return
        await _tri(state, nav, callback_data.plant_id)
        await deps.care.record_reading(
            actor,
            callback_data.plant_id,
            ReadingInput(check_kind=wording.check_kind, level=callback_data.level),
            operation_id=op_id(
                "tg",
                query.from_user.id,
                message_id_of(query),
                callback_data.plant_id,
                callback_data.level.value,
                callback_data.rev,
            ),
        )
        await state.set_state(TriageStates.photo)
        await nav.refresh()

    @router.message(TriageStates.photo, lambda m: photo_part(m) is not None)
    async def on_photo(
        message: Message,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
        albums: AlbumCollector,
        state: FSMContext,
    ) -> None:
        batch = await albums.collect(message)
        if batch is None:
            return
        # one batch at a time per chat: each reads the photo list, fetches, then writes it back
        async with _PHOTO_LOCKS.setdefault(message.chat.id, asyncio.Lock()):
            data = await state.get_data()
            tri: dict[str, Any] = data.get("tri") or {}
            if await _archived(deps, PlantId(tri["plant_id"])):
                await nav.refresh(notice=COPY.t(ctx.lang, "line.archived"))
                return
            ids: list[int] = list(tri.get("photo_ids", []))
            try:
                async with nav.working("upload_photo"):
                    for part in batch.messages:
                        found = photo_part(part)
                        if found is None or len(ids) >= DIAGNOSIS_MAX_PHOTOS:
                            continue
                        raw = await fetch_file(out, part, found[0])
                        att = await deps.photos.add(
                            actor,
                            PlantId(tri["plant_id"]),
                            raw,
                            source=PhotoSource.diagnosis,
                            operation_id=photo_op_id(part, found[1]),
                            album_id=batch.media_group_id,
                        )
                        if int(att.id) not in ids:
                            ids.append(int(att.id))
            except (ValidationFailed, PhotoFetchFailed) as exc:
                await nav.refresh(notice=photo_failure_line(exc, ctx.lang))
                return
            await state.update_data(tri={**tri, "photo_ids": ids})
        await nav.refresh()

    @router.callback_query(CancelFollowCb.filter())
    async def on_cancel_follow(
        query: CallbackQuery,
        callback_data: CancelFollowCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        assert query.message is not None
        lang = ctx.lang
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=COPY.t(lang, "line.archived"))
            return
        for occ in await deps.tasks.open_for_plant(callback_data.plant_id):
            if occ.kind is TaskKind.follow_up and occ.source_ref == (
                f"diagnosis:{callback_data.diagnosis_id}"
            ):
                await deps.tasks.cancel(actor, occ.id, reason="cancelled_from_card")
        text = getattr(query.message, "html_text", None) or ""
        lines = [
            COPY.t(lang, "tri.follow_cancelled") if line.startswith("📌") else line
            for line in text.split("\n")
        ]
        markup = getattr(query.message, "reply_markup", None)
        await out.edit(
            query.message.chat.id,
            query.message.message_id,
            View(text="\n".join(lines), rows=_plain_rows(markup, "pcf")),
        )

    @router.callback_query(RescueCb.filter())
    async def on_rescue(
        query: CallbackQuery,
        callback_data: RescueCb,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        assert query.message is not None
        lang = ctx.lang
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=COPY.t(lang, "line.archived"))
            return
        chat_id = query.message.chat.id
        plant = await deps.inventory.plant(callback_data.plant_id)
        view = await deps.care_advisor.current_plan(plant.id, lang=lang)
        episode = await deps.care_advisor.recovery_episode(plant.id, lang=lang)
        if view is not None and await _from_earlier_episode(deps, view, episode):
            view = None
        if view is None:
            # care-advisor 6.2: "being prepared" only while a plan can still arrive
            gone = episode is not None and episode.rescue is RescueState.unavailable
            key = "tri.rescue_unavailable" if gone else "tri.rescue_pending"
            await out.send(
                chat_id, View(text=COPY.t(lang, key, name=esc(plant.nickname))), persist=False
            )
            return
        head = COPY.t(
            lang,
            "plan.head",
            name=esc(plant.nickname),
            kind=COPY.t(lang, f"plan.kind.{view.plan_kind.value}"),
        )
        blocks = plan_view_blocks(view, head, ctx.today, lang)
        for text in split_text(blocks):
            sent = await out.send(chat_id, View(text=text))
            if sent.message_id is not None:
                await deps.message_map.record(chat_id, sent.message_id, plant.id)

    return router
