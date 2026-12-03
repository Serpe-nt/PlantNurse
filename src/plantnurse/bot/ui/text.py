"""Text helpers: the one escape and the one length function (bot-framework.md section 9.1)."""

from __future__ import annotations

import html
import re
from typing import Final

MESSAGE_LIMIT: Final = 4096  # UTF-16 units per message
CAPTION_LIMIT: Final = 1024  # UTF-16 units per caption

_TAG = re.compile(r"</?[A-Za-z][^>]*>")


def esc(value: object) -> str:
    """The only escape: every user-supplied or model-written string goes through it."""
    return html.escape(str(value), quote=True)


def rendered_length(text: str) -> int:
    """UTF-16 code units of the text after Telegram HTML parsing (tags count 0, entities one char)."""
    plain = html.unescape(_TAG.sub("", text))
    return len(plain.encode("utf-16-le")) // 2
