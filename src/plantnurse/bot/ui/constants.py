"""Bot-only constants and texts (bot-framework.md section 14) and the registry's refusal codes."""

from __future__ import annotations

from typing import Final

from plantnurse.bot.ui.copy import line
from plantnurse.domain.enums import Language

ALBUM_WAIT_S: Final = 1.5  # seconds after the last album part before the album closes
ALBUM_MAX_PARTS: Final = 10  # Telegram's album limit
WORKING_ACTION_INTERVAL_S: Final = 4  # a chat action shows for about 5 s
BACK_STACK_MAX: Final = 10  # entries kept on the back stack
PER_PAGE: Final = 8  # rows per list page
KEYBOARD_RECORD_DAYS: Final = 30  # how long a sent keyboard message stays on record
KEYBOARD_RECORD_MAX: Final = 500  # keyboard messages kept per chat
RETRY_AFTER_MAX_ATTEMPTS: Final = 5  # tries after a 429 before an operation fails
SHOWN_KEPT: Final = 500  # messages per chat whose last queued view is remembered
CARE_LINE_MAX_UNITS: Final = 200  # UTF-16 units of one extra care-message line
MAX_KEYBOARD_BUTTONS: Final = 100  # Telegram's limit per keyboard
MAX_ROW_BUTTONS: Final = 8  # Telegram's limit per row

GROUP_NOTICE: Final = line(
    Language.en, "group_notice"
)  # English; other languages: ui.copy.line(lang, "group_notice")
STRANGER_REFUSAL: Final = line(
    Language.en, "stranger_refusal"
)  # English; other languages: ui.copy.line(lang, "stranger_refusal")
ERROR_LINE: Final = line(
    Language.en, "error"
)  # English; other languages: ui.copy.line(lang, "error")
PERMISSION_LINE: Final = line(
    Language.en, "permission"
)  # English; other languages: ui.copy.line(lang, "permission")
GONE_LINE: Final = line(Language.en, "gone")  # English; other languages: ui.copy.line(lang, "gone")
QUESTION_DONE_LINE: Final = line(
    Language.en, "question_done"
)  # English; other languages: ui.copy.line(lang, "question_done")
STALE_BUTTON_LINE: Final = line(
    Language.en, "stale_button"
)  # English; other languages: ui.copy.line(lang, "stale_button")
UNAVAILABLE_LINE: Final = line(
    Language.en, "unavailable"
)  # English; other languages: ui.copy.line(lang, "unavailable")
FLOW_HINT_LINE: Final = line(
    Language.en, "flow_hint"
)  # English; other languages: ui.copy.line(lang, "flow_hint")
PHOTO_POINTER_LINE: Final = line(
    Language.en, "photo_pointer"
)  # English; other languages: ui.copy.line(lang, "photo_pointer")
SCREEN_STUB: Final = line(
    Language.en, "screen_stub"
)  # English; other languages: ui.copy.line(lang, "screen_stub")
WORKING_LINE: Final = line(
    Language.en, "working"
)  # English; other languages: ui.copy.line(lang, "working")
WORKING_AFTER_S: Final = 2  # a screen that takes longer than this to render shows the working state

# Refusal codes of the registry (ValidationFailed.reason); the field is the slot name.
BAD_ENTRY: Final = "bad_entry"
BAD_KEY: Final = "bad_key"
DUPLICATE_KEY: Final = "duplicate_key"
DUPLICATE_ROUTER: Final = "duplicate_router"
BAD_PREFIX: Final = "bad_prefix"
DUPLICATE_PREFIX: Final = "duplicate_prefix"
RESERVED_PREFIX: Final = "reserved_prefix"
WRONG_NAMESPACE: Final = "wrong_namespace"
CALLBACK_TOO_LONG: Final = "callback_too_long"
BAD_NAME: Final = "bad_name"
BAD_CODE: Final = "bad_code"
BAD_PARAMS_MODEL: Final = "bad_params_model"
DUPLICATE_NAME: Final = "duplicate_name"
DUPLICATE_CODE: Final = "duplicate_code"
ACTION_TARGET: Final = "action_target"
BAD_INTENT: Final = "bad_intent"
ALREADY_SET: Final = "already_set"
UNKNOWN_SCREEN: Final = "unknown_screen"
BAD_PARAMS: Final = "bad_params"
AFTER_FINALIZE: Final = "after_finalize"
NO_REGISTER_BOT: Final = "no_register_bot"
