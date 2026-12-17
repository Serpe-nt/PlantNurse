"""Constants of the nudges sub-package (one line of purpose each); its words are in copy.py."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

from plantnurse.bot.nudges.copy import line
from plantnurse.domain.enums import Language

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
TRANSLATION_RATIO: Final = 3  # a translation is at most RATIO / PER (1.5) times its English length
TRANSLATION_PER: Final = 2  # see TRANSLATION_RATIO
TRANSLATION_PLUS: Final = 40  # ...plus this many UTF-16 units (i18n.md 5.3 and 5.10)
PURGE_LOOKBACK_DAYS: Final = 2  # a purge redraws the care messages of today and this many days back
MIN_BULK: Final = 2  # "Mark N waterings done" appears from this many open waterings

# English forms of two lines the tests read; every reader's line comes from copy.line(lang, name)
PHOTO_KEPT_LINE: Final = line(Language.en, "photo_kept")
SNOOZE_REFUSED_LINE: Final = line(Language.en, "snooze_refused")
CADENCE_KEY: Final = "cadence_answered:"  # package_state key prefix, one per plant and chore kind
CADENCE_PAGES: Final = "cadence_pages:"  # package_state key prefix, one per nudge and member
