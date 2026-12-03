"""Telegram HTML pieces: close a partial text for a draft, clip it, split it into valid messages.

Lengths are UTF-16 units of the rendered text (tags count 0), the same measure as `rendered_length`.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Final, Literal

from plantnurse.bot.ui.text import MESSAGE_LIMIT

_TOKEN: Final = re.compile(
    r"<(/?)([A-Za-z][A-Za-z0-9-]*)[^>]*>|&(?:#\d+|#[xX][0-9A-Fa-f]+|[A-Za-z]+);|.", re.S
)
_PARTIAL_END: Final = re.compile(r"(<[^>]*|&#?[A-Za-z0-9]{0,8})$")
_EMPTY_PAIR: Final = re.compile(r"<([A-Za-z][A-Za-z0-9-]*)(?:\s[^>]*)?></\1>")
MIN_BREAK_SHARE: Final = (
    4  # a paragraph or line break must leave at least 1/4 of the limit in the part
)


@dataclass(frozen=True)
class _Tok:
    kind: Literal["open", "close", "text"]
    raw: str
    name: str
    units: int


def _units(raw: str) -> int:
    return len(html.unescape(raw).encode("utf-16-le")) // 2


def _tokens(text: str) -> tuple[list[_Tok], list[tuple[tuple[str, str], ...]]]:
    """Tokens (stray closing tags dropped) and, before each token, the open tags as (name, raw)."""
    toks: list[_Tok] = []
    stacks: list[tuple[tuple[str, str], ...]] = []
    stack: list[tuple[str, str]] = []
    for m in _TOKEN.finditer(text):
        raw = m.group(0)
        if m.group(2) is None:
            tok = _Tok("text", raw, "", _units(raw))
        elif m.group(1):
            if not stack or stack[-1][0] != m.group(2).lower():
                continue  # a closing tag with nothing to close
            tok = _Tok("close", raw, m.group(2).lower(), 0)
        else:
            tok = _Tok("open", raw, m.group(2).lower(), 0)
        stacks.append(tuple(stack))
        toks.append(tok)
        if tok.kind == "open":
            stack.append((tok.name, raw))
        elif tok.kind == "close":
            stack.pop()
    stacks.append(tuple(stack))
    return toks, stacks


def _render(toks: list[_Tok], stacks: list[tuple[tuple[str, str], ...]], a: int, b: int) -> str:
    """Tokens a to b as one valid fragment: tags open before a are reopened, tags open at b closed."""
    while a < b and toks[a].kind == "text" and toks[a].raw.isspace():
        a += 1
    while b > a and toks[b - 1].kind == "text" and toks[b - 1].raw.isspace():
        b -= 1
    body = "".join(t.raw for t in toks[a:b])
    out = (
        "".join(raw for _, raw in stacks[a])
        + body
        + "".join(f"</{n}>" for n, _ in reversed(stacks[b]))
    )
    previous = None
    while previous != out:  # a reopened tag that holds nothing is dropped
        previous, out = out, _EMPTY_PAIR.sub("", out)
    return out


def close_html(text: str) -> str:
    """A partial text made valid: an unfinished tag or entity at the end dropped, open tags closed."""
    text = _PARTIAL_END.sub("", text)
    toks, stacks = _tokens(text)
    return _render(toks, stacks, 0, len(toks)) if toks else ""


def clip_html(text: str, limit: int) -> str:
    """The longest valid start of the text within limit rendered units."""
    toks, stacks = _tokens(_PARTIAL_END.sub("", text))
    used = 0
    end = 0
    for i, tok in enumerate(toks):
        if used + tok.units > limit:
            break
        used += tok.units
        end = i + 1
    return _render(toks, stacks, 0, end)


def split_html(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Parts within limit units, cut at paragraph, line or word breaks; each part is valid HTML."""
    toks, stacks = _tokens(text)
    n = len(toks)
    cum = [0]
    for tok in toks:
        cum.append(cum[-1] + tok.units)
    parts: list[str] = []
    start = 0
    while start < n:
        used = 0
        i = start
        newlines = 0
        para = line = word = 0
        while i < n and used + toks[i].units <= limit:
            tok = toks[i]
            used += tok.units
            i += 1
            if tok.kind != "text":
                continue
            newlines = newlines + 1 if tok.raw == "\n" else 0
            if newlines >= 2:
                para = i
            if newlines >= 1:
                line = i
            if tok.raw == " ":
                word = i
        if i >= n:
            end = n
        else:
            floor = start + 1
            enough = limit // MIN_BREAK_SHARE
            end = next(
                (c for c in (para, line) if c >= floor and cum[c] - cum[start] >= enough),
                word if word >= floor else i,
            )
        piece = _render(toks, stacks, start, end)
        if piece:
            parts.append(piece)
        start = max(end, start + 1)
    return parts
