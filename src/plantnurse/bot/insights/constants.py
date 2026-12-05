"""Constants and copy of the insights sub-package (one line of purpose each)."""

from __future__ import annotations

from typing import Final

HISTORY_PER_PAGE: Final = 6  # care entries and readings on one History page
REPORT_PLANTS_PER_PAGE: Final = 10  # plants listed on one page of the health report
REPORT_BADGE: Final = (
    "📋 <b>Report ready</b>: your monthly plant report is waiting. Open it from Health report."
)
SPEND_PRESETS: Final = (5, 10, 20, 50)  # soft spend thresholds on offer, in US dollars a month
STATS_WEEKS: Final = 8  # weeks of care days shown in Stats
WRONG_NOTE_MAX: Final = 300  # characters of the note for "This profile looks wrong"
TOUR_STEPS: Final = 3  # screens of the guided tour

# Copy
WRONG_LABEL: Final = "🧐 This profile looks wrong"
WRONG_ASK: Final = "What looks wrong about the care profile for this species? Write a short note and I will rebuild it."
WRONG_TOO_LONG: Final = "Please keep the note under 300 characters."
WRONG_UNAVAILABLE: Final = (
    "I could not rebuild the profile just now. Nothing changed; please try again later."
)
WRONG_DONE: Final = "Profile rebuilt. It is an estimate until the admin reviews it."
NO_SPECIES_LINE: Final = "Name the species first, then I can rebuild its profile."
NOT_ALLOWED_LINE: Final = "Only the household admin can do that."
UPGRADE_LABEL: Final = "💡 Apply suggestion"
UPGRADE_CHANGED: Final = "That suggestion has changed, so nothing was recorded."
VOID_ASK: Final = "It stays in the list marked voided, and the plant's schedule is recalculated."
VOID_DONE: Final = "Voided."
ART_OFF_LINE: Final = "Art is off. Turn it on to use approved pictures."
PORTRAIT_LINE: Final = "Plant portrait: waiting for Meta's data-retention terms."

# How an art key reads on the Art screen (the part after the colon fills the braces).
ASSET_WORDS: Final = {
    "species": "picture of {}",
    "backdrop": "backdrop {}",
    "avatar": "bot profile picture {}",
    "splash": "welcome picture {}",
}
