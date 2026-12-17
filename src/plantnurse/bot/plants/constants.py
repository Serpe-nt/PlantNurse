"""Constants and copy of the plants sub-package (one line of purpose each)."""

from __future__ import annotations

from typing import Final

from plantnurse.bot.plants.copy import COPY, EN

IDENTIFY_MAX_PHOTOS: Final = 3  # photos sent for identification; more and the member picks
EARLIER_TODAY_HOURS: Final = 3  # "earlier today" is this many hours ago, never before midnight
WALK_PAGE_CHARS: Final = 3000  # rendered text budget of one soil-walk page, below the 4,096 limit
WALK_PAGE_PLANTS: Final = (
    8  # plants on one soil-walk page, so the keyboard stays well under 100 buttons
)
PHOTOS_PER_PAGE: Final = 1  # one photo per page: the photo is the screen
PHOTOS_ALL: Final = 10_000  # the protocol has no count call: ask for more than a plant can have
SEVERITY_PAGE: Final = 8  # plants per page of the triage list
DIAGNOSIS_MAX_PHOTOS: Final = 3  # photos sent with one diagnosis
PHOTO_PRIORITY: Final = (
    50  # after T44's chat handler (10), which runs first while a member is chatting
)

MARKERS: Final = "m"  # markers of what was just recorded, so Undo and Watered can be drawn

NEW_PHOTO: Final = "new_photo"

NAME_MAX: Final = 80  # longest typed species name taken at intake, so the room question always fits

# English texts other code (and its tests) imports; every other language: COPY.t(lang, key)
FETCH_FAILED_LINE: Final = COPY.t(EN, "line.fetch_failed")
HELD_FEED: Final = COPY.t(EN, "line.held_feed")  # the card's line for feeding the engine holds
NOT_ALLOWED_LINE: Final = COPY.t(EN, "line.not_allowed")
