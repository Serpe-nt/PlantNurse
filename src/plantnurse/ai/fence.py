"""Fences: user-written and model-written text goes into the request as labelled, escaped data.

ai-routes.md 3.6 rules 1 and 2. Truncations are counted in a process-wide counter that the gateway
drains into the `fence_truncations:<YYYY-MM>` package state key (ledger.add_fence_truncations).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Literal

_LABEL = re.compile(r"^[a-z][a-z0-9_]*$")
_ELLIPSIS = "…"
_truncations: Counter[str] = Counter()
_FENCED = re.compile(r'<data label="[a-z][a-z0-9_]*" source="(?:user|model)">.*?</data>', re.DOTALL)


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def fence(label: str, source: Literal["user", "model"], text: str, cap: int) -> str:
    """`<data label="LABEL" source="SOURCE">ESCAPED</data>`; a value over `cap` characters is cut to
    `cap - 1` characters plus an ellipsis, and the truncation is counted by label."""
    if not _LABEL.match(label):
        raise ValueError("fence label must be a lower-case identifier")
    if source not in ("user", "model"):
        raise ValueError("fence source must be user or model")
    if cap < 2:
        raise ValueError("fence cap must be at least 2")
    if len(text) > cap:
        text = text[: cap - 1] + _ELLIPSIS
        _truncations[label] += 1
    return f'<data label="{label}" source="{source}">{escape(text)}</data>'


def truncation_mark() -> Counter[str]:
    """The counter as it stands now, for `truncation_rewind`."""
    return Counter(_truncations)


def truncation_rewind(mark: Counter[str]) -> None:
    """Forget the truncations counted since `mark` (a trial render that was thrown away)."""
    _truncations.clear()
    _truncations.update(mark)


def drain_truncations() -> dict[str, int]:
    """Return and reset the truncations counted since the last drain."""
    out = dict(_truncations)
    _truncations.clear()
    return out


def entries(text: str) -> list[str]:
    """The text cut into whole lines, where a fenced value that spans lines stays in one entry. A line diff
    over entries never splits a fence, so a changed multi-line note is quoted whole and still escaped."""
    out: list[str] = []
    pending = ""
    for line in text.split("\n"):
        pending = f"{pending}\n{line}" if pending else line
        if pending.count("<data ") == pending.count("</data>"):  # escaped values hold no tag
            out.append(pending)
            pending = ""
    if pending:  # unreachable for text built by fence(); kept so nothing is ever dropped
        out.append(pending)
    return out


def strip_fences(text: str) -> str:
    """The text without fenced values (escaped content cannot hold a closing tag)."""
    return _FENCED.sub("", text)
