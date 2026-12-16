"""Bot-only constants and texts (bot-framework.md section 14) and the registry's refusal codes."""

from __future__ import annotations

from typing import Final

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

GROUP_NOTICE: Final = "I only work in private chats. Please message me directly."
STRANGER_REFUSAL: Final = (
    "Sorry, I look after one household's plants. Ask the household admin for an invite link."
)
ERROR_LINE: Final = "Something went wrong. Nothing was recorded twice; please try again."
PERMISSION_LINE: Final = "Only the household admin can do that."
GONE_LINE: Final = "That item no longer exists."
QUESTION_DONE_LINE: Final = "That question was already answered."
STALE_BUTTON_LINE: Final = "That button is out of date."
UNAVAILABLE_LINE: Final = "That is not available yet."
FLOW_HINT_LINE: Final = "Use the buttons, or tap Cancel."
PHOTO_POINTER_LINE: Final = "To add a plant from this photo, tap Add plant."
SCREEN_STUB: Final = "Menu moved below."
WORKING_LINE: Final = "Working on it…"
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
