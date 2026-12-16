"""Constants and copy of the chat sub-package (one line of purpose each)."""

from __future__ import annotations

from typing import Final

from plantnurse.bot.chat.copy import COPY, EN

DRAFT_INTERVAL_S: Final = 0.7  # least time between two sendMessageDraft updates of one answer
DRAFT_SHOW_UNITS: Final = 4000  # a longer draft shows this many units and an ellipsis (limit 4,096)
PICK_CANDIDATES: Final = 4  # the router's lexical pick holds at most this many plants
NOTE_LIMIT: Final = 2000  # characters of a note (domain.md section 6)
PHOTO_PRIORITY: Final = 10  # fallback priority: before T26's Add plant handler (50)
TEXT_PRIORITY: Final = 10  # text fallback priority
NEW_PHOTO: Final = (
    "new_photo"  # T26's screen that takes photos for the timeline; chat leaves them alone
)
TRIAGE: Final = "triage"  # T26's screen opened by Diagnose
MAX_DIAGNOSE_PHOTOS: Final = 3  # photos attached when Diagnose is tapped (T26 sends up to three)

# Keys in the bot's package state (one value per member)
PENDING_KEY: Final = "chat_pending:"  # a question waiting for the member to pick a plant
PHOTO_KEY: Final = "chat_photo:"  # a photo sent in chat, and whether the next text is its question

# English texts other code (and its tests) imports; every other language: COPY.t(lang, key)
ASK_LABEL: Final = "💬 Ask"  # the Ask card action; slot_label draws it in the reader's language
OUTAGE_LINE: Final = COPY.t(EN, "line.outage")
STALE_PICK_LINE: Final = COPY.t(EN, "line.stale_pick")
STALE_PHOTO_LINE: Final = COPY.t(EN, "line.stale_photo")
NOT_SAVED_LABEL: Final = COPY.t(EN, "label.not_saved")
FILE_FAILED_LINE: Final = COPY.t(EN, "line.file_failed")
CANT_ANSWER_LINE: Final = COPY.t(EN, "line.cant_answer")
