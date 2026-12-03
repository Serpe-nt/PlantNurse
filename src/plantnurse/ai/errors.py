"""Internal errors of the ai package. AIUnavailable and AIRequestRejected live in domain.errors."""

from __future__ import annotations

from plantnurse.domain.errors import AIError


class DateGuardViolation(AIError):
    """A, R or B holds a date or a clock time outside the allow-list (ai-routes.md 3.6 rule 4).

    The message names the kind of match only, never the text.
    """

    def __init__(self, part: str, kind: str) -> None:
        super().__init__(f"date guard: {kind} in {part}")
        self.part = part
        self.kind = kind


class LayoutError(AIError):
    """The assembler refused a message order (ai-routes.md 3.1 rule 4) or an impossible part."""


class SchemaError(ValueError):
    """A wire schema carries a limit or a recursive reference (ai-routes.md 3.4 rule 2)."""
