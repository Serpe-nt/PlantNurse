"""Which cadence questions sit on which page of a care message (care-rules.md 7.11, nudges.md 6).

A question is not an occurrence, so a page cannot pin it the way it pins items. The sink records, per nudge
and member, the questions of each page it builds; a redraw reads that record and never re-splits. A message
sent before the record existed carries all its questions on its last page.
"""

from __future__ import annotations

from typing import Any

from plantnurse.bot.nudges.constants import CADENCE_KEY, CADENCE_PAGES
from plantnurse.bot.nudges.runtime import Nudges
from plantnurse.domain.enums import TaskKind
from plantnurse.domain.ids import MemberId, NudgeId, PlantId
from plantnurse.domain.nudges import CadenceQuestion, CareMessageContent, Nudge, NudgePage


def answer_key(plant_id: PlantId, kind: TaskKind) -> str:
    return f"{CADENCE_KEY}{int(plant_id)}:{kind.value}"


def _code(q: CadenceQuestion) -> str:
    return f"{int(q.plant_id)}:{q.kind.value}"


def _key(nudge_id: NudgeId, member_id: MemberId) -> str:
    return f"{CADENCE_PAGES}{int(nudge_id)}:{int(member_id)}"


async def recorded(
    rt: Nudges, nudge_id: NudgeId, member_id: MemberId
) -> dict[str, list[str]] | None:
    async with rt.container.db.session() as session:
        found = await rt.deps.state.get(session, _key(nudge_id, member_id))
    if not isinstance(found, dict):
        return None
    return {str(k): [str(c) for c in v] for k, v in found.items() if isinstance(v, list)}


async def record_pages(
    rt: Nudges,
    nudge_id: NudgeId,
    member_id: MemberId,
    pages: dict[int, tuple[CadenceQuestion, ...]],
) -> None:
    """Remember the questions of the pages just planned, next to those of pages planned before."""
    if not pages:
        return
    mine = {
        str(no): [_code(q) for q in qs] for no, qs in pages.items()
    }  # an empty page clears an old plan
    old = await recorded(rt, nudge_id, member_id) or {}
    async with rt.container.db.transaction() as session:
        merged: dict[str, Any] = {**old, **mine}
        await rt.deps.state.set(session, _key(nudge_id, member_id), merged)


async def sent_codes(
    rt: Nudges, nudge_id: NudgeId, member_id: MemberId, page_nos: list[int]
) -> set[str]:
    """The questions already on pages that were sent (a retry does not ask them again)."""
    found = await recorded(rt, nudge_id, member_id) or {}
    return {c for no in page_nos for c in found.get(str(no), [])}


def remaining(content: CareMessageContent, sent: set[str]) -> tuple[CadenceQuestion, ...]:
    return tuple(q for q in content.cadence_questions if _code(q) not in sent)


async def page_questions(
    rt: Nudges, nudge: Nudge, page: NudgePage
) -> tuple[CadenceQuestion, ...] | None:
    """The cadence questions that sit on this page, in the order they were asked.

    None: no record and this is the member's last page, so it is a message sent before the record
    existed; the caller fits as many of all the questions as the page can hold.
    """
    content = nudge.content
    if not isinstance(content, CareMessageContent) or not content.cadence_questions:
        return ()
    found = await recorded(rt, nudge.id, page.member_id)
    if found is None:  # sent before the record existed: they were all on the member's last page
        pages = await rt.deps.nudge_store.pages(nudge.id)
        last = max((p.page_no for p in pages if p.member_id == page.member_id), default=0)
        return None if page.page_no >= last else ()
    mine = set(found.get(str(page.page_no), []))
    return tuple(q for q in content.cadence_questions if _code(q) in mine)
