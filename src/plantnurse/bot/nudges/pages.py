"""Drawing a nudge page: the list, a sheet, and re-rendering every copy of a page (nudges.md section 6)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable

from plantnurse.bot.nudges.cadence import page_questions
from plantnurse.bot.nudges.constants import NOTICE_RESERVE, QUESTIONS_PER_PAGE
from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.render import (
    Ctx,
    Lookups,
    care_page,
    make_ctx,
    more_view,
    question_sizes,
)
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.bot.nudges.sheets import render_sheet
from plantnurse.bot.nudges.singles import admin_view, alert_view, claim_view, quiet_view
from plantnurse.bot.ui.constants import MAX_KEYBOARD_BUTTONS
from plantnurse.bot.ui.out import EditOutcome
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import View
from plantnurse.domain.enums import NudgeKind, TaskState
from plantnurse.domain.errors import NotFound, ValidationFailed
from plantnurse.domain.ids import NudgeId, OccurrenceId
from plantnurse.domain.nudges import CadenceQuestion, CareMessageContent, Nudge, NudgePage

logger = logging.getLogger(__name__)


class RedrawFailed(Exception):
    """Some copies of a changed page could not be edited just now. An event subscriber lets it propagate, so
    the outbox retries the redraw with backoff (events.md rule 2); a copy already redrawn is a no-op then."""


GONE = (
    EditOutcome.not_found,
    EditOutcome.forbidden,
)  # the copy is gone or the member blocked the bot


async def fit_questions(
    c: Ctx, nudge: Nudge, page: NudgePage, *, compact: bool, notice: str | None
) -> tuple[CadenceQuestion, ...]:
    """A page without a record carries as many of the message's questions as fit its text and buttons.

    Sized like the planner does it (each question at its longest); the rest are not shown.
    """
    content = nudge.content
    assert isinstance(content, CareMessageContent)
    base = await care_page(
        c,
        nudge,
        page.chat_id,
        page.page_no,
        frozenset(page.occurrence_ids),
        compact=compact,
        notice=notice,
    )
    used = (
        rendered_length(base.text) + NOTICE_RESERVE
    )  # room kept for a notice, as the planner does
    buttons = sum(len(row) for row in base.rows)
    fit: list[CadenceQuestion] = []
    for q, size in await question_sizes(c, nudge, content.cadence_questions):
        used += size
        buttons += 3  # Keep, Half as often and Stop for this plant
        if len(fit) == QUESTIONS_PER_PAGE or used > MESSAGE_LIMIT or buttons > MAX_KEYBOARD_BUTTONS:
            break
        fit.append(q)
    return tuple(fit)


async def page_view(
    rt: Nudges,
    page: NudgePage,
    viewer: Actor,
    *,
    notice: str | None = None,
    compact: bool = False,
    look: Lookups | None = None,
    kept_notice: bool = False,
) -> View:
    """The list view of one page, from its pinned occurrences and the current state.

    kept_notice: the notice is one kept from an earlier tap, not one this draw brings.
    """
    nudge = await rt.deps.nudge_store.get(page.nudge_id)
    kind = nudge.kind
    c = await make_ctx(rt, viewer, reminder=kind is NudgeKind.evening_reminder, look=look)
    if kind in (NudgeKind.care_message, NudgeKind.evening_reminder):
        listed = rt.mem.more.get((page.chat_id, page.message_id))
        if listed is not None:  # this copy is showing a More list
            view = await more_view(c, nudge, page, listed, compact=compact, notice=notice)
            if view is not None:
                return view
            # nothing left behind it: the list; a notice kept from the open one goes, a fresh one stays
            rt.mem.more.pop((page.chat_id, page.message_id), None)
            if kept_notice:
                rt.mem.notices.pop((page.chat_id, page.message_id), None)
                notice = None
        questions = await page_questions(rt, nudge, page)
        if questions is None:
            questions = await fit_questions(c, nudge, page, compact=compact, notice=notice)
        view = await care_page(
            c,
            nudge,
            page.chat_id,
            page.page_no,
            frozenset(page.occurrence_ids),
            compact=compact,
            notice=notice,
            questions=questions,
        )
        if rendered_length(view.text) > MESSAGE_LIMIT and not compact:
            return await page_view(
                rt, page, viewer, notice=notice, compact=True, look=look, kept_notice=kept_notice
            )
        return view
    single = {
        NudgeKind.urgent_alert: alert_view,
        NudgeKind.quiet_week_note: quiet_view,
        NudgeKind.claim_question: claim_view,
        NudgeKind.admin_notice: admin_view,
    }[kind]
    return await single(c, nudge)


async def put(
    rt: Nudges, chat_id: int, message_id: int, build: Callable[[bool], Awaitable[View]]
) -> EditOutcome:
    """Edit a message through the render queue; a "too long" rejection falls back to the compact form."""
    outcome = EditOutcome.failed
    for compact in (False, True):
        try:
            view = await build(compact)
            if rt.out.shown(chat_id, message_id) == view:
                # already on its way or on the message: one edit per change, not a second one that waits
                # out the coalescing window
                return EditOutcome.not_modified
            outcome = await rt.out.edit(chat_id, message_id, view)
        except ValidationFailed:
            outcome = EditOutcome.too_long
        if outcome is not EditOutcome.too_long:
            break
    if outcome in (EditOutcome.failed, EditOutcome.too_long):
        logger.warning("nudge page not edited", extra={"outcome": outcome.value})
    return outcome


async def keep_notice(rt: Nudges, page: NudgePage, viewer: Actor, notice: str | None) -> str | None:
    """A notice stays on its page across redraws that other people's changes cause; a tap there clears it.

    The text is kept as drawn, so it is dropped once its reader's language is no longer the one it was drawn in.
    """
    key = (page.chat_id, page.message_id)
    lang = await rt.language(viewer)
    if notice is not None:
        rt.mem.notices[key] = (lang, notice)
        return notice
    kept = rt.mem.notices.get(key)
    if kept is not None and kept[0] is not lang:
        del rt.mem.notices[key]
        return None
    return kept[1] if kept is not None else None


async def show_list(
    rt: Nudges,
    page: NudgePage,
    viewer: Actor,
    *,
    notice: str | None = None,
    look: Lookups | None = None,
) -> EditOutcome:
    rt.mem.sheets.pop((page.chat_id, page.message_id), None)
    kept = notice is None
    notice = await keep_notice(rt, page, viewer, notice)
    return await put(
        rt,
        page.chat_id,
        page.message_id,
        lambda compact: page_view(
            rt, page, viewer, notice=notice, compact=compact, look=look, kept_notice=kept
        ),
    )


async def show_sheet(
    rt: Nudges,
    page: NudgePage,
    viewer: Actor,
    occurrence_id: OccurrenceId,
    *,
    notice: str | None = None,
    look: Lookups | None = None,
) -> EditOutcome:
    rt.mem.sheets[(page.chat_id, page.message_id)] = occurrence_id
    notice = await keep_notice(rt, page, viewer, notice)

    async def build(_compact: bool) -> View:
        c = await make_ctx(rt, viewer, look=look)
        return await render_sheet(c, page.chat_id, occurrence_id, surface="page", notice=notice)

    return await put(rt, page.chat_id, page.message_id, build)


async def rerender_page(
    rt: Nudges,
    page: NudgePage,
    touched: frozenset[OccurrenceId],
    look: Lookups | None = None,
) -> EditOutcome | None:
    """Redraw one copy after a change. A sheet open on an item that someone else just handled goes back to
    the list with a one-line notice; a sheet on another item stays as it is. A missing copy is skipped."""
    key = (page.chat_id, page.message_id)
    if (await rt.deps.users.member(page.member_id)).removed_at is not None:
        return None  # flows/members stubbed this copy once; it is never edited again
    viewer = await rt.viewer(page.member_id)
    lang = await rt.language(viewer)  # this copy's reader, not whoever made the change
    if rt.mem.bulk.pop(key, None) is not None:  # the preview is stale now: drop it and say so
        return await show_list(
            rt, page, viewer, notice=COPY.t(lang, "line.list_changed"), look=look
        )
    sheet = rt.mem.sheets.get(key)
    if sheet is None or sheet not in touched:
        if sheet is not None:
            return None
        return await show_list(rt, page, viewer, look=look)
    try:
        occ = await rt.deps.tasks.get(sheet)
    except NotFound:  # purged with its plant: the same as withdrawn, the list is all that is left
        return await show_list(rt, page, viewer, look=look)
    own = occ.resolved_by is not None and occ.resolved_by == viewer.member_id
    if occ.state in (TaskState.open, TaskState.snoozed) or own:
        return await show_sheet(rt, page, viewer, sheet, look=look)
    plant = await rt.deps.inventory.plant(occ.plant_id)
    if occ.state in (
        TaskState.cancelled,
        TaskState.superseded,
    ):  # nobody handled it: it was withdrawn
        return await show_list(
            rt, page, viewer, notice=COPY.t(lang, "note.withdrawn", name=plant.nickname), look=look
        )
    who = await rt.deps.users.member(occ.resolved_by) if occ.resolved_by is not None else None
    notice = (
        COPY.t(lang, "note.handled_by", who=who.display_name, name=plant.nickname)
        if who is not None
        else COPY.t(lang, "note.handled", name=plant.nickname)
    )
    return await show_list(rt, page, viewer, notice=notice, look=look)


async def rerender_pages(
    rt: Nudges, pages: Iterable[tuple[NudgePage, frozenset[OccurrenceId]]]
) -> int:
    """Redraw every copy once; returns how many edits Telegram failed (a copy that is gone does not count)."""
    look = Lookups()  # every copy of one change reads the occurrences and plants once
    failed = 0
    for page, touched in pages:
        try:
            if await rerender_page(rt, page, touched, look) is EditOutcome.failed:
                failed += 1
        except (NotFound, ValidationFailed) as exc:
            logger.info("nudge page skipped", extra={"error_type": type(exc).__name__})
        except Exception as exc:  # one broken copy never stops the others
            logger.error("nudge page not redrawn", extra={"error_type": type(exc).__name__})
    return failed


async def rerender_occurrences(rt: Nudges, ids: Iterable[OccurrenceId]) -> int:
    """Every copy of every page that shows one of these occurrences, once each."""
    found: dict[int, tuple[NudgePage, set[OccurrenceId]]] = {}
    for oid in dict.fromkeys(ids):
        for page in await rt.deps.nudge_store.pages_for_occurrence(oid):
            found.setdefault(int(page.id), (page, set()))[1].add(oid)
    return await rerender_pages(rt, [(p, frozenset(t)) for p, t in found.values()])


async def rerender_nudge(rt: Nudges, nudge_id: NudgeId) -> int:
    pages = await rt.deps.nudge_store.pages(nudge_id)
    return await rerender_pages(rt, [(p, frozenset()) for p in pages])
