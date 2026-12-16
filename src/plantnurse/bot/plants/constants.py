"""Constants and copy of the plants sub-package (one line of purpose each)."""

from __future__ import annotations

from typing import Final

IDENTIFY_MAX_PHOTOS: Final = 3  # photos sent for identification; more and the member picks
EARLIER_TODAY_HOURS: Final = 3  # "earlier today" is this many hours ago, never before midnight
YESTERDAY_HOURS: Final = 24  # "yesterday" is this many hours ago
WALK_PAGE_CHARS: Final = 3000  # rendered text budget of one soil-walk page, below the 4,096 limit
WALK_PAGE_PLANTS: Final = (
    8  # plants on one soil-walk page, so the keyboard stays well under 100 buttons
)
PHOTOS_PER_PAGE: Final = 1  # one photo per page: the photo is the screen
SEVERITY_PAGE: Final = 8  # plants per page of the triage list
DIAGNOSIS_MAX_PHOTOS: Final = 3  # photos sent with one diagnosis
PHOTO_PRIORITY: Final = (
    50  # after T44's chat handler (10), which runs first while a member is chatting
)

MARKERS: Final = "m"  # markers of what was just recorded, so Undo and Watered can be drawn

NEW_PHOTO: Final = "new_photo"

# Copy
CANCEL_LABEL: Final = "✖ Cancel"
NOT_A_PHOTO_LINE: Final = "That did not look like a photo. Please send it as a photo."
FETCH_FAILED_LINE: Final = (
    "I could not fetch that photo. It may be too large; please send it again."
)
HELD_FEED: Final = "Hold off feeding for now"  # the card's line for feeding the engine holds
NOT_ALLOWED_LINE: Final = "You cannot do that here."
TOO_LATE_UNDO_LINE: Final = "Too late to undo. The admin can still correct it."
ARCHIVED_LINE: Final = "This plant is archived."
NOT_CHECKED_LINE: Final = "Not checked: this plant's task is a water change or top-up."
UNKNOWN_NAME_LINE: Final = "Please type a name."
NAME_MAX: Final = 80  # longest typed species name taken at intake, so the room question always fits
NAME_TOO_LONG_LINE: Final = "Please use a shorter name."
