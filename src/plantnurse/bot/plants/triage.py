"""Triage: severity list, symptoms, a reading, an optional photo, diagnosis and its card (brief step 5)."""

from __future__ import annotations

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
    fetch_file,
    make_router,
    message_id_of,
    op_id,
    photo_failure_line,
    photo_op_id,
    photo_part,
)
from plantnurse.bot.plants.constants import (
    ARCHIVED_LINE,
    CANCEL_LABEL,
    DIAGNOSIS_MAX_PHOTOS,
    HELD_FEED,
    NOT_CHECKED_LINE,
    SEVERITY_PAGE,
)
from plantnurse.bot.plants.readings import reading_buttons
from plantnurse.bot.plants.states import TriageStates
from plantnurse.bot.ui.albums import AlbumCollector
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import MESSAGE_LIMIT, esc, rendered_length
from plantnurse.bot.ui.theme import ACTION_WORD, STATUS_MARK, STATUS_WORD, fmt_date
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
from plantnurse.domain.care_advisor import PlanView
from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import (
    DecisionAction,
    DiagnosisAction,
    FeedAdvice,
    PhotoSource,
    PlanKind,
    PlantStatus,
    SymptomKind,
    TaskKind,
)
from plantnurse.domain.errors import AIError, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.domain.services import (
    DiagnosisContent,
    Plant,
    ReadingInput,
)

logger = logging.getLogger(__name__)
GROUP = "TriageStates"
FEEDS = (DiagnosisAction.feed, DiagnosisAction.feed_half_strength)


def _symptom_label(kind: SymptomKind) -> str:
    return kind.value.replace("_", " ").capitalize()


def _cancel() -> tuple[Button, ...]:
    return (Button(label=CANCEL_LABEL, callback_data=TriCb(act="cancel").pack()),)


class TriageScreen(Screen[TriageParams]):
    name = "triage"
    code = "pt"
    params_model = TriageParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: TriageParams) -> View:
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        tri: dict[str, Any] = data.get("tri") or {}
        plant_id = params.plant_id or (tri.get("plant_id") if step is not None else None)
        if plant_id is None:
            return await self._list(ctx, data.get("tri_page", 0))
        plant = await ctx.deps.inventory.plant(plant_id)
        head = f"🩺 <b>{esc(plant.nickname)}</b> · Triage"
        if plant.archived_at is not None:  # nothing to look into, and no AI call for it
            return View(text=f"{head}\n{ARCHIVED_LINE}")
        if step is None and tri.get("finished") and tri.get("plant_id") == int(plant.id):
            step = "done"
        elif step is None or tri.get("plant_id") != int(plant.id):
            step, tri = "symptoms", {"plant_id": int(plant.id), "symptoms": [], "photo_ids": []}
        if step == "symptoms":
            return self._symptoms(plant, head, tri)
        if step == "reading":
            return await self._reading(ctx, plant, head)
        if step == "photo":
            return self._photo(plant, head, tri)
        if step == "busy":
            return View(text=f"{head}\nLooking closely…", rows=(_cancel(),))
        return self._done(plant, head, tri)

    async def _list(self, ctx: ScreenContext, page_no: int) -> View:
        plants = await ctx.deps.inventory.plants()
        ordered = sorted(
            plants, key=lambda p: (-list(PlantStatus).index(p.status), p.nickname, p.id)
        )
        page = paginate(ordered, page_no, SEVERITY_PAGE)
        rows: list[tuple[Button, ...]] = [
            (
                Button(
                    label=f"{STATUS_MARK[p.status]} {p.nickname} · {STATUS_WORD[p.status]}",
                    callback_data=TriCb(act="plant", plant_id=p.id).pack(),
                ),
            )
            for p in page.items
        ]
        nav_row = page_row(page, lambda n: TriCb(act="page", page=n).pack())
        if nav_row:
            rows.append(nav_row)
        text = "🩺 <b>Triage</b>\nWhich plant needs a look? The most urgent come first."
        if not plants:
            text = "🩺 <b>Triage</b>\nThere are no plants yet."
        return View(text=text, rows=tuple(rows))

    @staticmethod
    def _symptoms(plant: Plant, head: str, tri: dict[str, Any]) -> View:
        chosen = set(tri.get("symptoms", []))
        buttons = [
            Button(
                label=f"{'✅ ' if kind.value in chosen else ''}{_symptom_label(kind)}",
                callback_data=TriSymCb(plant_id=plant.id, symptom=kind).pack(),
            )
            for kind in SymptomKind
        ]
        rows = [tuple(buttons[i : i + 2]) for i in range(0, len(buttons), 2)]
        rows.append(
            (
                Button(
                    label="Next →",
                    intent=ButtonIntent.main,
                    callback_data=TriCb(act="go", plant_id=plant.id).pack(),
                ),
            )
        )
        rows.append(_cancel())
        return View(text=f"{head}\nWhat do you see? Tap everything that applies.", rows=tuple(rows))

    async def _reading(self, ctx: ScreenContext, plant: Plant, head: str) -> View:
        wording = await ctx.deps.care_advisor.check_wording(plant.id)
        if wording is None:
            return View(text=f"{head}\n{NOT_CHECKED_LINE}", rows=(_skip(plant), _cancel()))
        rev = plant.care_state_revision
        lines = [head, "A soil check helps a lot.", esc(wording.question), esc(wording.method_hint)]
        rows = (
            reading_buttons(
                wording,
                lambda level: TriReadCb(plant_id=plant.id, level=level, rev=rev).pack(),
            ),
            _skip(plant, "Cannot check now"),
            _cancel(),
        )
        return View(text="\n".join(lines), rows=rows)

    @staticmethod
    def _photo(plant: Plant, head: str, tri: dict[str, Any]) -> View:
        count = len(tri.get("photo_ids", []))
        lines = [head, "Send up to three photos of the problem, or go on without."]
        if count:
            lines.append(f"📷 {count} attached.")
        return View(
            text="\n".join(lines),
            rows=(
                (
                    Button(
                        label="🩺 Diagnose now",
                        intent=ButtonIntent.main,
                        callback_data=TriCb(act="diag", plant_id=plant.id).pack(),
                    ),
                ),
                _cancel(),
            ),
        )

    def _done(self, plant: Plant, head: str, tri: dict[str, Any]) -> View:
        reg = _registry(self._c)
        if tri.get("unavailable"):
            lines = [
                head,
                "I could not diagnose this just now. Please check the soil, then try again.",
            ]
            rows = (
                (
                    Button(
                        label="🔁 Try again",
                        callback_data=TriCb(act="diag", plant_id=plant.id).pack(),
                    ),
                ),
                (screen_button(reg, "👆 Check soil", "check_soil", _check(plant)),),
                _cancel(),
            )
            return View(text="\n".join(lines), rows=rows)
        return View(
            text=f"{head}\n✅ The diagnosis is above. Replies to it are about {esc(plant.nickname)}.",
            rows=(
                (
                    screen_button(
                        reg, "🪴 Open plant", "plant_card", PlantParams(plant_id=plant.id)
                    ),
                ),
                (Button(label="🩺 Triage another", callback_data=TriCb(act="list").pack()),),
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


def action_line(item_action: DiagnosisAction, wording: str, advice: GuardedAdvice) -> str:
    """One thing to do now, passed through the guarded advice: a held action never reads as an instruction."""
    if item_action is DiagnosisAction.water and advice.action is not DecisionAction.water:
        return ACTION_WORD[advice.action]
    if item_action in FEEDS and advice.feed is FeedAdvice.held:
        return HELD_FEED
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
) -> str | None:
    spec = content.follow_up
    if spec is None:
        return None
    if diagnosis_id is not None:
        for occ in await deps.tasks.open_for_plant(plant_id):
            if occ.kind is TaskKind.follow_up and occ.source_ref == f"diagnosis:{diagnosis_id}":
                return f"📌 Check again on {fmt_date(occ.due_on)}: {esc(spec.what_to_look_for)}"
    due = today + timedelta(days=spec.due_in_days)
    return f"📌 Check again on {fmt_date(due)}: {esc(spec.what_to_look_for)}"


def card_blocks(
    plant: Plant, result: DiagnosisResult, advice: GuardedAdvice, follow_up: str | None
) -> list[str]:
    content = result.content
    status = content.suggested_status or plant.status
    blocks = [
        f"{STATUS_MARK[status]} <b>{esc(plant.nickname)}</b> · diagnosis",
        esc(content.summary),
    ]
    mark = "" if content.suggested_status is None else " (suggested; a person confirms)"
    blocks.append(f"Status: {STATUS_WORD[status]}{mark}")
    blocks.append(f"How sure: about {round(result.confidence * 100)}% (an estimate)")
    if content.causes:
        blocks.append("<b>Likely causes</b>")
        blocks += [f"• {esc(c.label)}: {esc(c.evidence)}" for c in content.causes]
    if content.actions:
        blocks.append("<b>What to do now</b>")
        blocks += [f"• {action_line(a.action, a.wording, advice)}" for a in content.actions]
    if content.do_not:
        blocks.append("<b>What not to do</b>")
        blocks += [f"• {esc(d)}" for d in content.do_not]
    if follow_up:
        blocks.append(follow_up)
    return blocks


def card_rows(
    plant: Plant, result: DiagnosisResult, *, critical: bool
) -> tuple[tuple[Button, ...], ...]:
    rows: list[tuple[Button, ...]] = []
    if result.content.follow_up is not None and result.diagnosis_id is not None:
        rows.append(
            (
                Button(
                    label="Cancel the follow-up",
                    callback_data=CancelFollowCb(
                        plant_id=plant.id, diagnosis_id=int(result.diagnosis_id)
                    ).pack(),
                ),
            )
        )
    if critical:
        rows.append(
            (Button(label="🛟 Rescue plan", callback_data=RescueCb(plant_id=plant.id).pack()),)
        )
    return tuple(rows)


async def send_card(
    out: TelegramOut,
    deps: BotDeps,
    chat_id: int,
    plant: Plant,
    result: DiagnosisResult,
    today: date,
) -> None:
    """The diagnosis card: its own message(s), never the navigation screen, recorded in MessageMap."""
    advice = await deps.engine.guarded_advice(plant.id)
    diagnosis_id = None if result.diagnosis_id is None else int(result.diagnosis_id)
    follow = await follow_up_line(deps, plant.id, diagnosis_id, result.content, today)
    status = result.content.suggested_status or plant.status
    messages = split_text(card_blocks(plant, result, advice, follow))
    rows = card_rows(plant, result, critical=status is PlantStatus.critical)
    for index, text in enumerate(messages):
        last = index == len(messages) - 1
        sent = await out.send(chat_id, View(text=text, rows=rows if last else ()))
        if sent.message_id is not None:
            await deps.message_map.record(chat_id, sent.message_id, plant.id)


def plan_view_blocks(plan: PlanView, head: str) -> list[str]:
    """The plan as the care advisor guards it now: a held step is marked on hold, never an instruction."""
    blocks = [head]
    for step in plan.steps:
        day = "Today" if step.day_offset == 0 else f"Day {step.day_offset}"
        if step.held:
            what = step.action.value.replace("_", " ")
            blocks.append(f"• {day}: ⏸ On hold ({what}): {esc(step.held_reason or step.wording)}")
        else:
            blocks.append(f"• {day}: {esc(step.wording)}")
    if plan.standing_instructions:
        blocks.append(esc(plan.standing_instructions))
    return blocks


PLAN_HEAD: dict[PlanKind, str] = {
    PlanKind.rescue: "rescue plan",
    PlanKind.second_opinion: "revised plan",
    PlanKind.staged: "recovery plan",
}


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
    if isinstance(result, DiagnosisResult):
        await send_card(out, deps, chat_id, plant, result, today)
        tri["unavailable"] = False
    else:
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
            await nav.refresh(notice=ARCHIVED_LINE)
            return
        if act == "cancel":
            await state.clear()
            await nav.back()
        elif act in ("start", "plant") and plant_id is not None:
            await _begin(state, nav, plant_id)
            await nav.open("triage", TriageParams(plant_id=plant_id))
        elif act == "page":
            await state.update_data(tri_page=callback_data.page)
            await nav.refresh()
        elif act == "list":
            await state.clear()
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
            )
        else:
            await nav.refresh()

    @router.callback_query(TriSymCb.filter())
    async def on_symptom(
        query: CallbackQuery,
        callback_data: TriSymCb,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=ARCHIVED_LINE)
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
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=ARCHIVED_LINE)
            return
        wording = await deps.care_advisor.check_wording(callback_data.plant_id)
        if wording is None:
            await nav.refresh(notice=NOT_CHECKED_LINE)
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
                callback_data.rev,
            ),
        )
        await state.set_state(TriageStates.photo)
        await nav.refresh()

    @router.message(TriageStates.photo, lambda m: photo_part(m) is not None)
    async def on_photo(
        message: Message,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
        albums: AlbumCollector,
        state: FSMContext,
    ) -> None:
        batch = await albums.collect(message)
        if batch is None:
            return
        data = await state.get_data()
        tri: dict[str, Any] = data.get("tri") or {}
        if await _archived(deps, PlantId(tri["plant_id"])):
            await nav.refresh(notice=ARCHIVED_LINE)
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
            await nav.refresh(notice=photo_failure_line(exc))
            return
        await state.update_data(tri={**tri, "photo_ids": ids})
        await nav.refresh()

    @router.callback_query(CancelFollowCb.filter())
    async def on_cancel_follow(
        query: CallbackQuery,
        callback_data: CancelFollowCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        assert query.message is not None
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=ARCHIVED_LINE)
            return
        for occ in await deps.tasks.open_for_plant(callback_data.plant_id):
            if occ.kind is TaskKind.follow_up and occ.source_ref == (
                f"diagnosis:{callback_data.diagnosis_id}"
            ):
                await deps.tasks.cancel(actor, occ.id, reason="cancelled_from_card")
        text = getattr(query.message, "html_text", None) or ""
        lines = [
            "📌 Follow-up cancelled." if line.startswith("📌") else line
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
        deps: BotDeps,
        nav: Navigator,
        out: TelegramOut,
    ) -> None:
        assert query.message is not None
        if await _archived(deps, callback_data.plant_id):
            await nav.refresh(notice=ARCHIVED_LINE)
            return
        chat_id = query.message.chat.id
        plant = await deps.inventory.plant(callback_data.plant_id)
        view = await deps.care_advisor.current_plan(plant.id)
        if view is None:
            await out.send(
                chat_id,
                View(
                    text=f"🛟 {esc(plant.nickname)}: the rescue plan is being prepared; you will see it here."
                ),
                persist=False,
            )
            return
        head = f"🛟 <b>{esc(plant.nickname)}</b> · {PLAN_HEAD[view.plan_kind]}"
        blocks = plan_view_blocks(view, head)
        for text in split_text(blocks):
            sent = await out.send(chat_id, View(text=text))
            if sent.message_id is not None:
                await deps.message_map.record(chat_id, sent.message_id, plant.id)

    return router
