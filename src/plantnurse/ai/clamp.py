"""Code-side clamps (ai-routes.md 10): ranges and lengths are enforced after parsing, never in schemas.

`Clamps` collects the name of every field it had to change, in order; the gateway call's `postprocess`
returns that list and it becomes the ledger row's `clamped_fields`. The route-specific clamp functions
belong to the feature tasks; they use these helpers and constants.
"""

from __future__ import annotations

from typing import Final

# --- starting values (ai-routes.md 10) ---------------------------------------------------------
MAX_IDENTIFY_CANDIDATES: Final = 3  # starting value
MAX_DIAGNOSE_CAUSES: Final = 5  # starting value
FOLLOW_UP_DAYS: Final = (1, 30)  # starting value: diagnose follow_up.due_in_days
MAX_STAGES: Final = 8  # starting value: diagnose and rescue_plan stages
STAGE_DAY_OFFSET: Final = (0, 60)  # starting value
CONFIDENCE: Final = (0.0, 1.0)  # starting value
SUMMARY_CHARS: Final = 1_200  # starting value: summarise.summary
MAX_SUGGESTIONS: Final = 5  # starting value: summarise.suggestions
HEALTH_DIGEST_CHARS: Final = 600  # starting value: weekly_review.health_digest

_ELLIPSIS = "…"


def cut_at_word(text: str, cap: int) -> str:
    """`text` cut to at most `cap` characters at a word boundary, with an ellipsis when cut."""
    if len(text) <= cap:
        return text
    head = text[: cap - 1]
    space = head.rfind(" ")
    if space > 0:
        head = head[:space]
    return head.rstrip() + _ELLIPSIS


class Clamps:
    """Applies limits and remembers which fields changed."""

    def __init__(self) -> None:
        self.fields: list[str] = []

    def number[N: (int, float)](self, name: str, value: N, low: N, high: N) -> N:
        clamped = min(max(value, low), high)
        if clamped != value:
            self.fields.append(name)
        return clamped

    def text(self, name: str, value: str, cap: int) -> str:
        cut = cut_at_word(value, cap)
        if cut != value:
            self.fields.append(name)
        return cut

    def keep[T](self, name: str, items: tuple[T, ...], limit: int) -> tuple[T, ...]:
        if len(items) > limit:
            self.fields.append(name)
            return items[:limit]
        return items

    def note(self, name: str) -> None:
        """Record a clamp the caller applied itself (a reordering, a dropped entry)."""
        self.fields.append(name)

    def result(self) -> tuple[str, ...]:
        return tuple(self.fields)
