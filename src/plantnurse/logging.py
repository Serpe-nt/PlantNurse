"""One JSON-lines log stream on stdout, with redaction on every formatted record.

Logs carry identifiers and types, never message text, captions, chat answers or initData. Exception
messages are not logged either (only the type and the stack frames).
"""

from __future__ import annotations

import json
import logging
import re
import sys
import traceback
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from aiogram.types.update import UpdateTypeLookupError

from plantnurse.config import Settings

if TYPE_CHECKING:
    from aiogram.types import Update

REDACTED = "[REDACTED]"

# A Telegram bot token: digits, a colon, then 30 or more URL-safe characters. Real tokens carry 35;
# the margin also catches the 34-character shape used in the acceptance example.
_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Authorization:\s*tma\s+[^\s\"\\]+", re.IGNORECASE),
    re.compile(r"(?<!\d)\d{5,}:[A-Za-z0-9_-]{30,}"),  # no word boundary: URLs carry /bot<token>
    re.compile(r"sk-ant-[A-Za-z0-9_-]+"),
    re.compile(r"hash=[0-9a-fA-F]{64}"),
)

_RESERVED = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "taskName"}
_MIN_SECRET_LENGTH = 4


class Redactor:
    def __init__(self, secrets: Iterable[str] = ()) -> None:
        literals = sorted(
            {s for s in secrets if len(s) >= _MIN_SECRET_LENGTH}, key=len, reverse=True
        )
        self._literals = re.compile("|".join(re.escape(s) for s in literals)) if literals else None

    def __call__(self, text: str) -> str:
        for pattern in _PATTERNS:
            text = pattern.sub(
                lambda m: (
                    "Authorization: tma " + REDACTED
                    if m.group(0).lower().startswith("authorization")
                    else REDACTED
                ),
                text,
            )
        if self._literals is not None:
            text = self._literals.sub(REDACTED, text)
        return text

    def value(self, value: Any) -> Any:
        if isinstance(value, str):
            return self(value)
        if isinstance(value, dict):
            return {self.value(k): self.value(v) for k, v in value.items()}
        if isinstance(value, list | tuple | set | frozenset):
            return [self.value(v) for v in value]
        if value is None or isinstance(value, bool | int | float):
            return value
        return self(str(value))


class JsonFormatter(logging.Formatter):
    def __init__(self, redact: Redactor) -> None:
        super().__init__()
        self._redact = redact

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED:
                entry[key] = value
        if record.exc_info and record.exc_info[0] is not None:
            entry["exc_type"] = record.exc_info[0].__name__
            entry["stack"] = [
                f"{f.filename}:{f.lineno} {f.name}"
                for f in traceback.extract_tb(record.exc_info[2])
            ]
        line = json.dumps(self._redact.value(entry), ensure_ascii=False, default=str)
        return self._redact(line)


class _StripQuery(logging.Filter):
    """uvicorn.access: drop the query string from the request path (it can carry initData)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if (
            isinstance(record.args, tuple)
            and len(record.args) >= 3
            and isinstance(record.args[2], str)
        ):
            path: str = record.args[2]
            record.args = (*record.args[:2], path.split("?", 1)[0], *record.args[3:])
        return True


_STDLIB_PROPAGATING = ("uvicorn", "uvicorn.error", "uvicorn.access", "aiogram", "sqlalchemy")


# Their INFO and DEBUG records carry request URLs (coordinates, a typed city) and bodies (chat text,
# photos), so they stay at WARNING whatever LOG_LEVEL says. httpx2 is the HTTP layer of the SDK.
_FIXED_AT_WARNING = (
    "sqlalchemy.engine",
    "aiosqlite",
    "httpx",
    "httpx2",
    "httpcore",
    "anthropic",
    "aiohttp",
)

# Their DEBUG records print whole updates and FSM data (message text), so they log at INFO at most.
_AT_MOST_INFO = ("aiogram",)


def configure_logging(settings: Settings, stream: Any = None) -> None:
    """One JSON handler on the root logger; libraries propagate to it and keep no handlers."""
    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(JsonFormatter(Redactor(settings.secret_values())))
    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(settings.log_level)

    for name in _STDLIB_PROPAGATING:
        lib = logging.getLogger(name)
        lib.handlers.clear()
        lib.propagate = True
    access = logging.getLogger("uvicorn.access")
    for old_filter in [f for f in access.filters if isinstance(f, _StripQuery)]:
        access.removeFilter(old_filter)
    access.addFilter(_StripQuery())

    # SQL text and parameters never reach a log, whatever LOG_LEVEL is (aiosqlite logs call
    # arguments at DEBUG), nor do HTTP client URLs and bodies.
    for name in _FIXED_AT_WARNING:
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in _AT_MOST_INFO:
        logging.getLogger(name).setLevel(max(root.level, logging.INFO))


def update_fields(update: Update) -> dict[str, int | str | None]:
    """Identifiers and the update type only: never text, captions or callback data."""
    fields: dict[str, int | str | None] = {
        "update_id": update.update_id,
        "update_type": None,
        "user_id": None,
        "chat_id": None,
        "message_id": None,
    }
    try:
        fields["update_type"] = update.event_type
        event = update.event
    except UpdateTypeLookupError:
        fields["update_type"] = "unknown"
        return fields
    holder = getattr(event, "message", None) or event  # a callback query points at its message
    user = getattr(event, "from_user", None)
    chat = getattr(holder, "chat", None)
    fields["user_id"] = getattr(user, "id", None)
    fields["chat_id"] = getattr(chat, "id", None)
    fields["message_id"] = getattr(holder, "message_id", None)
    return fields
