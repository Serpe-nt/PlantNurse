"""When a projected date no longer applies to what is shown beside it."""

from __future__ import annotations

from plantnurse.domain.engine import GuardedAdvice
from plantnurse.domain.enums import DecisionAction, EvidenceKind


def reading_decides(advice: GuardedAdvice) -> bool:
    """A reading is the newest fact and it says water now.

    The estimate and the next day were projected before the reading; beside "water now" they would
    contradict it ("Water · Sat 26 Dec (estimate)"), so surfaces leave them out.
    """
    return (
        advice.action is DecisionAction.water
        and bool(advice.evidence)
        and advice.evidence[0].kind is EvidenceKind.reading
    )
