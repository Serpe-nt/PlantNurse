"""The rich variant of the care message and the health report (behind TG_RICH_MESSAGES, off by default).

A rich message is built from the same HTML the plain message uses, so its words and its length are the plain
message's. Any API error on the rich send falls back to the plain HTML message for that send. A rich send whose outcome is
unknown (a timeout, or a 429 that is not waited out) is never repeated, rich or plain.
"""

from __future__ import annotations

import logging
from html.parser import HTMLParser
from typing import Any

from aiogram.exceptions import TelegramAPIError, TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import SendRichMessage
from aiogram.types import (
    InputRichBlockList,
    InputRichBlockListItem,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichMessage,
    RichTextBold,
    RichTextCode,
    RichTextItalic,
    RichTextStrikethrough,
    RichTextUnderline,
    RichTextUrl,
)

from plantnurse.bot.ui.keyboard import to_markup
from plantnurse.bot.ui.out import SendResult, SendState, TelegramOut
from plantnurse.config import Settings
from plantnurse.domain.bot_framework import View

logger = logging.getLogger(__name__)

HEADING_SIZE = 3  # relative size of the first line of a rich message (1 is the largest)
BULLET = "• "


class _Inline(HTMLParser):
    """Telegram HTML inline tags to rich text (nested lists of strings and styled parts)."""

    WRAP = {"b": RichTextBold, "strong": RichTextBold, "i": RichTextItalic, "em": RichTextItalic}
    WRAP_MORE = {"u": RichTextUnderline, "s": RichTextStrikethrough, "code": RichTextCode}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, dict[str, str | None], list[Any]]] = [("", {}, [])]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.stack.append((tag, dict(attrs), []))

    def handle_endtag(self, tag: str) -> None:
        if len(self.stack) < 2 or self.stack[-1][0] != tag:
            return
        name, attrs, children = self.stack.pop()
        node: Any
        if name in self.WRAP:
            node = self.WRAP[name](text=children)
        elif name in self.WRAP_MORE:
            node = self.WRAP_MORE[name](text=children)
        elif name == "a" and attrs.get("href"):
            node = RichTextUrl(text=children, url=attrs["href"] or "")
        else:
            node = children
        self.stack[-1][2].append(node)

    def handle_data(self, data: str) -> None:
        self.stack[-1][2].append(data)

    def result(self) -> list[Any]:
        while len(self.stack) > 1:  # an unclosed tag: keep its text
            _, _, children = self.stack.pop()
            self.stack[-1][2].extend(children)
        return self.stack[0][2]


def inline(html: str) -> list[Any]:
    parser = _Inline()
    parser.feed(html)
    parser.close()
    return parser.result()


def rich_message(html: str) -> InputRichMessage:
    """The rich form of a plain HTML message: the first line a heading, bullet lines a list, the rest paragraphs."""
    blocks: list[Any] = []
    items: list[InputRichBlockListItem] = []

    def flush() -> None:
        if items:
            blocks.append(InputRichBlockList(items=list(items)))
            items.clear()

    first = True
    for line in html.split("\n"):
        if not line.strip():
            flush()
            continue
        if line.startswith(BULLET):
            items.append(
                InputRichBlockListItem(
                    blocks=[InputRichBlockParagraph(text=inline(line[len(BULLET) :]))]
                )
            )
            continue
        flush()
        if first:
            blocks.append(InputRichBlockSectionHeading(text=inline(line), size=HEADING_SIZE))
        else:
            blocks.append(InputRichBlockParagraph(text=inline(line)))
        first = False
    flush()
    return InputRichMessage(blocks=blocks)


async def send_view(
    out: TelegramOut,
    settings: Settings,
    chat_id: int,
    view: View,
    *,
    retry_after: bool = True,
    silent: bool = False,
) -> SendResult:
    """Send a pushed view: rich when the flag is on and the view has no photo, else (or on an API error) plain HTML."""
    if not settings.tg_rich_messages or view.photo is not None:
        return await out.send(chat_id, view, retry_after=retry_after, silent=silent)
    method = SendRichMessage(
        chat_id=chat_id,
        rich_message=rich_message(view.text),
        reply_markup=to_markup(view.rows, styles=settings.tg_button_styles),
        disable_notification=silent or None,
    )
    try:
        message = await out.call(chat_id, method, retry_after=retry_after, timed=True)
    except TelegramRetryAfter:
        return SendResult(state=SendState.uncertain, error="retry_after")  # not repeated
    except TelegramNetworkError:
        return SendResult(state=SendState.uncertain, error="network")  # it may have arrived
    except TelegramAPIError as exc:
        logger.info("rich send refused", extra={"error_type": type(exc).__name__})
        return await out.send(chat_id, view, retry_after=retry_after, silent=silent)
    return SendResult(state=SendState.sent, message_id=message.message_id)
