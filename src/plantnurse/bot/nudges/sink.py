"""NudgeSink: render one member's copy of a nudge and send it, page by page (nudges.md section 4).

The sink applies no rule of its own: the release job decided eligibility, timing and cut-off. It sends through
TelegramOut with retry_after=False, never retries, never writes to the NudgeStore and never records care.
Rendering reads current state through the protocols and makes no AI call.
"""

from __future__ import annotations

import logging

from plantnurse.bot.insights.rich import send_view
from plantnurse.bot.nudges.cadence import record_pages, remaining, sent_codes
from plantnurse.bot.nudges.render import care_page, make_ctx, plan_pages, units_of
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.bot.nudges.singles import admin_view, alert_view, claim_view, quiet_view
from plantnurse.bot.ui.out import SendState
from plantnurse.domain.actor import member_actor
from plantnurse.domain.bot_framework import View
from plantnurse.domain.enums import DeliveryReason, NudgeKind
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import OccurrenceId
from plantnurse.domain.nudges import (
    CadenceQuestion,
    CareMessageContent,
    ClaimQuestionContent,
    Delivery,
    DeliveryFailed,
    DeliveryOutcome,
    DeliverySent,
    DeliveryUncertain,
    Nudge,
    PageSent,
    UrgentAlertContent,
)

logger = logging.getLogger(__name__)
FAILURE = {"forbidden": DeliveryReason.blocked, "chat_not_found": DeliveryReason.chat_not_found}


class BotNudgeSink:
    def __init__(self, rt: Nudges) -> None:
        self._rt = rt

    async def _views(
        self, nudge: Nudge, delivery: Delivery, chat_id: int
    ) -> list[tuple[int, tuple[OccurrenceId, ...], View]]:
        """(page number, pinned occurrences, view) for what this delivery still has to send."""
        rt = self._rt
        member = await rt.deps.users.member(delivery.member_id)
        viewer = member_actor(member.id, member.role)
        c = await make_ctx(rt, viewer, reminder=nudge.kind is NudgeKind.evening_reminder)
        if nudge.kind in (NudgeKind.care_message, NudgeKind.evening_reminder):
            pinned = {o for p in delivery.pages for o in p.occurrence_ids}
            todo = [u for u in units_of(nudge.content) if not pinned & set(u.ids)]  # type: ignore[arg-type]
            first = max((p.page_no for p in delivery.pages), default=0) + 1
            asking: tuple[CadenceQuestion, ...] = ()
            if isinstance(nudge.content, CareMessageContent):  # a retry skips what was sent already
                sent = await sent_codes(
                    rt, nudge.id, delivery.member_id, [p.page_no for p in delivery.pages]
                )
                asking = remaining(nudge.content, sent)
            planned = await plan_pages(
                c, nudge, chat_id, todo, first_page=first == 1, questions=asking
            )
            await record_pages(
                rt,
                nudge.id,
                delivery.member_id,
                {first + i: qs for i, (_, qs) in enumerate(planned)},
            )
            out = []
            for i, (units, qs) in enumerate(planned):
                ids = tuple(o for u in units for o in u.ids)
                view = await care_page(c, nudge, chat_id, first + i, frozenset(ids), questions=qs)
                out.append((first + i, ids, view))
            return out
        single = {
            NudgeKind.urgent_alert: alert_view,
            NudgeKind.quiet_week_note: quiet_view,
            NudgeKind.claim_question: claim_view,
            NudgeKind.admin_notice: admin_view,
        }[nudge.kind]
        ids = (
            (nudge.content.occurrence_id,)
            if isinstance(nudge.content, ClaimQuestionContent)
            else ()
        )
        return [(1, ids, await single(c, nudge))]

    async def deliver(self, nudge: Nudge, delivery: Delivery) -> DeliveryOutcome:
        rt = self._rt
        deps, out = rt.deps, rt.out
        chat_id = (await deps.users.member(delivery.member_id)).telegram_user_id
        views = await self._views(nudge, delivery, chat_id)
        sent: list[PageSent] = []
        for page_no, ids, view in views:
            try:
                if nudge.kind is NudgeKind.care_message:  # the rich variant (flag off: plain)
                    result = await send_view(out, deps.settings, chat_id, view, retry_after=False)
                else:
                    result = await out.send(chat_id, view, retry_after=False)
            except ValidationFailed as exc:
                logger.error(
                    "nudge page not sendable", extra={"nudge_id": int(nudge.id), "field": exc.field}
                )
                return DeliveryFailed(reason=DeliveryReason.rejected, pages=tuple(sent))
            if result.state is SendState.sent and result.message_id is not None:
                sent.append(
                    PageSent(
                        page_no=page_no,
                        chat_id=chat_id,
                        message_id=result.message_id,
                        occurrence_ids=ids,
                    )
                )
                content = nudge.content
                if isinstance(content, UrgentAlertContent) and nudge.plant_id is not None:
                    await deps.message_map.record(chat_id, result.message_id, nudge.plant_id)
                continue
            if result.state is SendState.uncertain or result.error == "network":
                return DeliveryUncertain(pages=tuple(sent))
            return DeliveryFailed(
                reason=FAILURE.get(result.error or "", DeliveryReason.rejected), pages=tuple(sent)
            )
        if not sent:  # a retry with every item already sent, or nothing left to show
            if delivery.pages:
                return DeliverySent(
                    pages=tuple(
                        PageSent(
                            page_no=p.page_no,
                            chat_id=p.chat_id,
                            message_id=p.message_id,
                            occurrence_ids=p.occurrence_ids,
                        )
                        for p in delivery.pages
                    )
                )
            return DeliveryFailed(reason=DeliveryReason.rejected)
        return DeliverySent(pages=tuple(sent))
