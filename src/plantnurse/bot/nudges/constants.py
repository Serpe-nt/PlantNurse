"""Constants and copy of the nudges sub-package (one line of purpose each)."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

NAME_UNITS: Final = (
    64  # display-name limit (domain.md section 6), used to size the longest state of an item
)
WORST_NAME: Final = (
    "🌿" * NAME_UNITS
)  # astral characters count 2 units each: the longest a name can render
QUESTIONS_PER_PAGE: Final = 6  # most cadence questions on one page: 3 buttons each, far below 100
NOTICE_RESERVE: Final = 240  # UTF-16 units kept free on every page for a notice or the working line
ITEMS_PER_PAGE: Final = 24  # most items on one page, so the keyboard stays far below 100 buttons
ITEM_BUTTONS_PER_ROW: Final = 4  # item-number buttons per keyboard row
UNDO_BUTTONS_MAX: Final = 4  # most Undo buttons shown on one page
PHOTO_WAIT: Final = timedelta(
    minutes=15
)  # how long "Send photo" waits for the next photo in a chat
PHOTO_PRIORITY: Final = (
    5  # the explicit "Send photo" wait goes before T44 chat (10) and T26 photos (50)
)
MIN_BULK: Final = 2  # "Mark N waterings done" appears from this many open waterings

# Copy
BACK_TO_LIST: Final = "← Back to the list"
TOO_LATE_UNDO_LINE: Final = "Too late to undo. The admin can still correct it."
ALREADY_UNDONE_LINE: Final = "That was already undone."
UNDONE_LINE: Final = "Undone."
NOT_ALLOWED_LINE: Final = "You cannot do that here."
SNOOZE_REFUSED_LINE: Final = "That one cannot be snoozed."
SEND_PHOTO_LINE: Final = "Send the photo now, as a photo, and I will add it to the plant."
PHOTO_KEPT_LINE: Final = "The photo is saved on the plant. That request is already closed."
PHOTO_NOT_ADDED_LINE: Final = "That did not look like a photo. Please send it as a photo."
COMPARE_FAILED_LINE: Final = "The photo is saved, but I could not compare it just now."
LIST_CHANGED_LINE: Final = "The list changed; tap again."
CADENCE_ASK: Final = "was left 3 times. Keep it, do it half as often, or stop it for this plant?"
CADENCE_ANSWERED: Final = {  # the line that replaces the buttons, by answer code
    "keep": "keeping it.",
    "half": "half as often.",
    "stop": "stopped for this plant.",
}
CADENCE_STALE_LINE: Final = "That question was already answered:"
CADENCE_GONE_LINE: Final = "That question is no longer open."
CADENCE_PLANT_GONE_LINE: Final = "That plant is no longer here."
CADENCE_NOT_A_CHORE_LINE: Final = "That chore cannot be changed."
CADENCE_KEY: Final = "cadence_answered:"  # package_state key prefix, one per plant and chore kind
CADENCE_PAGES: Final = "cadence_pages:"  # package_state key prefix, one per nudge and member
