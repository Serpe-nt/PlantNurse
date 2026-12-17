"""Constants and copy of the insights sub-package (one line of purpose each)."""

from __future__ import annotations

from typing import Final

from plantnurse.bot.insights.copy import COPY
from plantnurse.domain.enums import Language

HISTORY_PER_PAGE: Final = 6  # care entries and readings on one History page
BUTTON_LABEL_CHARS: Final = (
    24  # characters of a reading's wording kept on a Void button (the date tells rows apart)
)
REPORT_PLANTS_PER_PAGE: Final = 10  # plants listed on one page of the health report
REPORT_BADGE: Final = COPY.t(Language.en, "help.badge_report")
SPEND_PRESETS: Final = (5, 10, 20, 50)  # soft spend thresholds on offer, in US dollars a month
STATS_WEEKS: Final = 8  # weeks of care days shown in Stats
WRONG_NOTE_MAX: Final = 300  # characters of the note for "This profile looks wrong"
TOUR_STEPS: Final = 3  # screens of the guided tour

# Copy
WRONG_LABEL: Final = COPY.t(Language.en, "wrong.label")
WRONG_ASK: Final = COPY.t(Language.en, "wrong.ask")
WRONG_TOO_LONG: Final = COPY.t(Language.en, "wrong.too_long")
WRONG_UNAVAILABLE: Final = COPY.t(Language.en, "wrong.unavailable")
WRONG_DONE: Final = COPY.t(Language.en, "wrong.done")
NO_SPECIES_LINE: Final = COPY.t(Language.en, "wrong.no_species")
NOT_ALLOWED_LINE: Final = COPY.t(Language.en, "line.not_allowed")
UPGRADE_LABEL: Final = COPY.t(Language.en, "upgrade.label")
UPGRADE_CHANGED: Final = COPY.t(Language.en, "upgrade.changed")
VOID_ASK: Final = COPY.t(Language.en, "void.ask")
VOID_DONE: Final = COPY.t(Language.en, "void.done")
ART_OFF_LINE: Final = COPY.t(Language.en, "art.off_line")
PORTRAIT_LINE: Final = COPY.t(Language.en, "art.portrait")

# How an art key reads on the Art screen (the part after the colon fills the braces).
ASSET_WORDS: Final = {
    kind: COPY.t(Language.en, f"asset.{kind}").replace("{name}", "{}")
    for kind in ("species", "backdrop", "avatar", "splash")
}  # English patterns; asset_label() words them per reader
