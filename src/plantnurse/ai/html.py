"""The Telegram HTML subset for chat answers (ai-routes.md Chat rule 6).

`sanitise` keeps b, i, u, s, code, pre, a (with an http, https or tg href) and blockquote; every other tag is
stripped, a closing tag without an opening one is dropped, a tag still open at the end is closed, and a bare
less-than, greater-than or ampersand becomes its entity. Inside `pre` only `code` is kept. The model's own
words are kept; nothing is added except the closing tags.
"""

from __future__ import annotations

import html
import re

ALLOWED = frozenset({"b", "i", "u", "s", "code", "pre", "a", "blockquote"})
_TAG = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)((?:\s[^<>]*)?)/?>")
_ENTITY = re.compile(r"&(?:amp|lt|gt|quot|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});")
_HREF = re.compile(r"""\bhref\s*=\s*(?:"([^"<>]*)"|'([^'<>]*)')""", re.IGNORECASE)
_SCHEMES = ("http://", "https://", "tg://")


def _text(chunk: str) -> str:
    """Escape what is not already an entity."""
    out: list[str] = []
    i = 0
    while i < len(chunk):
        ch = chunk[i]
        if ch == "&":
            m = _ENTITY.match(chunk, i)
            if m:
                out.append(m.group(0))
                i = m.end()
                continue
            out.append("&amp;")
        elif ch == "<":
            out.append("&lt;")
        elif ch == ">":
            out.append("&gt;")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _open(name: str, attrs: str) -> str | None:
    """The opening tag to emit, or None when it is dropped."""
    if name != "a":
        return f"<{name}>"
    found = _HREF.search(attrs)
    href = (found.group(1) or found.group(2) or "").strip() if found else ""
    if not href.lower().startswith(_SCHEMES):
        return None
    return f'<a href="{_text(href).replace(chr(34), "&quot;")}">'


def sanitise(text: str) -> str:
    out: list[str] = []
    stack: list[tuple[str, bool]] = []  # (tag name, emitted)
    pos = 0
    for m in _TAG.finditer(text):
        out.append(_text(text[pos : m.start()]))
        pos = m.end()
        closing, name = bool(m.group(1)), m.group(2).lower()
        if name not in ALLOWED:
            continue
        if closing:
            names = [n for n, _ in stack]
            if name not in names:
                continue
            while stack:  # close what was left open inside, then the tag itself
                n, emitted = stack.pop()
                if emitted:
                    out.append(f"</{n}>")
                if n == name:
                    break
            continue
        in_pre = any(n == "pre" for n, _ in stack)
        if (in_pre and name != "code") or (stack and stack[-1][0] == "code"):
            continue  # pre holds only code; code holds no tag
        tag = _open(name, m.group(3))
        if tag is None:
            continue
        stack.append((name, True))
        out.append(tag)
    out.append(_text(text[pos:]))
    while stack:
        n, _ = stack.pop()
        out.append(f"</{n}>")
    return "".join(out)


def plain_text(sanitised: str) -> str:
    """The sanitised HTML with its tags removed and its entities unescaped (Chat rule 18)."""
    return html.unescape(re.sub(r"<[^>]+>", "", sanitised))
