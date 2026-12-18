"""Route `guard_check`: a finished chat answer is checked against the plant's holds (Chat rule 7).

When `Engine.guarded_advice` holds watering or feeding, the answer is judged by the model before it is final.
If it advises against a hold, or the check is refused or fails, a correction line written in code is added
for each such hold: the non-model path is the line itself. No hold, no call.
"""

from __future__ import annotations

import logging
from typing import Final

from plantnurse.ai.copy import AI
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import CallContext, Gateway
from plantnurse.ai.layout import Parts
from plantnurse.ai.routes import FENCE_CAPS
from plantnurse.domain.ai import GuardCheckOutput
from plantnurse.domain.engine import Hold
from plantnurse.domain.enums import Language, Route
from plantnurse.domain.errors import AIError

logger = logging.getLogger(__name__)

# --- starting values (ai-routes.md Chat rule 7: starting wording; the texts live in ai/copy.py) -----
WATER_CORRECTION: Final = AI.t(Language.en, "guard.water")  # the English wording
FEED_CORRECTION: Final = AI.t(Language.en, "guard.feed")

# The whole finished answer is judged: a cut would hide advice at its end from the check (Chat rule 7). A chat
# answer is at most 16,000 tokens; this is far above that in characters, so it never cuts one in practice.
ANSWER_CAP: Final = 200_000  # starting value
# -------------------------------------------------------------------------------------------------

CORRECTION_KEYS: Final = {"water": "guard.water", "feed": "guard.feed"}


def _holds_text(holds: tuple[Hold, ...]) -> str:
    lines: list[str] = []
    for hold in holds:
        cap = FENCE_CAPS["evidence"]
        lines.append(f"Hold on {hold.kind}: {fence('evidence', 'user', hold.reason, cap)}")
        for line in hold.evidence:
            kind = "estimate" if line.is_estimate else "fact"
            lines.append(f"- {kind}: {fence('evidence', 'user', line.summary, cap)}")
    return "\n".join(lines)


class GuardChecker:
    def __init__(self, gateway: Gateway) -> None:
        self._gateway = gateway

    async def correction(
        self, holds: tuple[Hold, ...], answer: str, ctx: CallContext, lang: Language = Language.en
    ) -> tuple[str, ...]:
        """The correction lines to append to `answer`, water first, in the asker's language; empty without
        a hold or when the answer complies. A check that did not give an answer corrects every hold."""
        kinds = [k for k in ("water", "feed") if any(h.kind == k for h in holds)]
        if not kinds:
            return ()
        parts = Parts(
            input_text="\n".join(
                [
                    _holds_text(tuple(h for h in holds if h.kind in kinds)),
                    "Draft answer:",
                    fence("answer", "model", answer, ANSWER_CAP),
                ]
            )
        )
        verdict: GuardCheckOutput | None = None
        try:
            result = await self._gateway.run(Route.guard_check, parts, ctx=ctx)
            if result.ok and isinstance(result.output, GuardCheckOutput):
                verdict = result.output
        except AIError:  # outage, a rejected request, a date guard fault: the non-model path
            logger.warning("guard check failed; the correction lines are added")
        flagged = {
            "water": verdict is None or verdict.contradicts_water_hold,
            "feed": verdict is None or verdict.contradicts_feed_hold,
        }
        return tuple(AI.t(lang, CORRECTION_KEYS[k]) for k in kinds if flagged[k])
