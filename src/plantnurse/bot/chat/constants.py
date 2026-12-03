"""Constants and copy of the chat sub-package (one line of purpose each)."""

from __future__ import annotations

from typing import Final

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

# Copy
HEADER_LINE: Final = "Talking about the {name}. Send a message or a photo."
LEFT_LINE: Final = "Left the chat about the {name}."
ABOUT_LINE: Final = "About the {name}:"
PICK_LINE: Final = "Which plant is this about?"
GENERAL_LABEL: Final = "Not about one plant"
REFUSED_LINE: Final = "I can't help with that one. Your care log and reminders still work."
OUTAGE_LINE: Final = (
    "I can't reach my plant knowledge right now. Logging care and readings still works."
)
STALE_PICK_LINE: Final = "That question is out of date. Please send it again."
STALE_PHOTO_LINE: Final = "That photo is out of date. Please send it again."
ASK_PHOTO_LINE: Final = "What would you like to know about the photo? Send your question."
PHOTO_OFFER_LINE: Final = "Got your photo of the {name}. What next?"
ONE_PHOTO_LINE: Final = "I can look at one photo at a time, so I used the first."
NOT_A_PHOTO_LINE: Final = "That did not look like a photo. Please send it as a photo."
ADMIN_ONLY_LINE: Final = "Only the admin can change this."
SUGGESTION_DONE_LINE: Final = "That update was already handled."
SUGGESTION_FAILED_LINE: Final = "That change did not fit, so nothing was changed."
SAVED_LABEL: Final = "✅ Saved to notes"
NOT_SAVED_LABEL: Final = "⚠️ Could not save that answer"
SAVE_LABEL: Final = "📝 Save to notes"
LEAVE_LABEL: Final = "👋 Leave"
DIAGNOSE_LABEL: Final = "🩺 Diagnose"
ASK_PHOTO_LABEL: Final = "💬 Ask about this photo"
CONFIRM_LABEL: Final = "✅ Confirm"
DISMISS_LABEL: Final = "✖ Dismiss"
ASK_LABEL: Final = "💬 Ask"
FILE_FAILED_LINE: Final = "I could not fetch that photo. It may be too large; please send it again."
CANT_ANSWER_LINE: Final = "I can't answer that one right now. Please try again."
