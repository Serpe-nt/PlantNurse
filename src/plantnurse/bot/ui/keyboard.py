"""Views to inline keyboards: intents, capability flags and the lock mark (bot-framework.md sections 8.7, 12)."""

from __future__ import annotations

from typing import Final

from aiogram.types import (
    CopyTextButton,
    DisabledButton,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    WebAppInfo,
)

from plantnurse.bot.ui.callbacks import UnavailableCallback
from plantnurse.bot.ui.constants import MAX_KEYBOARD_BUTTONS, MAX_ROW_BUTTONS
from plantnurse.bot.ui.theme import LOCK_MARK
from plantnurse.domain.bot_framework import Button, ButtonIntent
from plantnurse.domain.errors import ValidationFailed

STYLE_OF: Final[dict[ButtonIntent, str]] = {
    ButtonIntent.main: "primary",
    ButtonIntent.done: "success",
    ButtonIntent.destructive: "danger",
}


def lock_label(label: str) -> str:
    return label if label.startswith(LOCK_MARK) else f"{LOCK_MARK} {label}"


def to_button(button: Button, *, styles: bool) -> InlineKeyboardButton:
    """One button. With styles off no request carries style or disabled.

    An unavailable button with styles on is the Bot API's disabled button: the API wants exactly one
    action field, so it carries no callback data (a disabled button does nothing anyway).
    """
    if button.intent is ButtonIntent.unavailable:
        label = lock_label(button.label)
        if styles:
            return InlineKeyboardButton(text=label, disabled=DisabledButton())
        assert button.key is not None  # Button's validator guarantees it
        return InlineKeyboardButton(
            text=label, callback_data=UnavailableCallback(key=button.key).pack()
        )
    style = STYLE_OF.get(button.intent) if styles else None
    if button.web_app is not None:
        return InlineKeyboardButton(
            text=button.label, style=style, web_app=WebAppInfo(url=button.web_app)
        )
    if button.copy_text is not None:
        return InlineKeyboardButton(
            text=button.label, style=style, copy_text=CopyTextButton(text=button.copy_text)
        )
    return InlineKeyboardButton(
        text=button.label, style=style, url=button.url, callback_data=button.callback_data
    )


def to_markup(rows: tuple[tuple[Button, ...], ...], *, styles: bool) -> InlineKeyboardMarkup | None:
    """The inline keyboard of a view, or None for no keyboard. Checks the Telegram limits."""
    if not rows:
        return None
    if sum(len(r) for r in rows) > MAX_KEYBOARD_BUTTONS or any(
        not 1 <= len(r) <= MAX_ROW_BUTTONS for r in rows
    ):
        raise ValidationFailed(field="rows", reason="too_long")
    return InlineKeyboardMarkup(
        inline_keyboard=[[to_button(b, styles=styles) for b in row] for row in rows]
    )
