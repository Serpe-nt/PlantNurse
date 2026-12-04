"""The recording transport does not model sendRichMessage: store it as the HTML text it was built from."""

from __future__ import annotations

from typing import Any

from aiogram import Bot
from aiogram.methods import SendRichMessage, TelegramMethod

from tests.bot.conftest import Harness

TAGS = {
    "RichTextBold": "b",
    "RichTextItalic": "i",
    "RichTextUnderline": "u",
    "RichTextStrikethrough": "s",
    "RichTextCode": "code",
}


def inline(node: Any) -> str:
    if isinstance(node, str):
        return node.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if isinstance(node, list):
        return "".join(inline(n) for n in node)
    inner = inline(node.text)
    tag = TAGS.get(type(node).__name__)
    if tag:
        return f"<{tag}>{inner}</{tag}>"
    url = getattr(node, "url", None)
    return f'<a href="{url}">{inner}</a>' if url else inner


def block(b: Any) -> list[str]:
    if hasattr(b, "items"):  # a list of bullet items
        return [f"• {' '.join(' '.join(block(x)) for x in item.blocks)}" for item in b.items]
    return [inline(b.text)]


def flatten(m: SendRichMessage) -> str:
    """The message as the HTML lines the plain send carries (bullets as bullet lines)."""
    lines: list[str] = []
    for b in m.rich_message.blocks or []:
        lines += block(b)
    return "\n".join(lines)


def model_rich_sends(h: Harness) -> None:
    session: Any = h.session
    original = session._handle

    async def handle(bot: Bot, m: TelegramMethod[Any]) -> Any:
        if isinstance(m, SendRichMessage):
            return session._send(bot, m, text=flatten(m), photo=None)
        return await original(bot, m)

    session._handle = handle
