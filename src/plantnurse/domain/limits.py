"""Text length limits (domain.md section 6). Services refuse longer values with ValidationFailed."""

from __future__ import annotations

PLANT_NICKNAME = 40
ROOM_NAME = 40
MEMBER_DISPLAY_NAME = 64
NOTE = 2_000
SYMPTOM_NOTE = 500
DECISION_REASON = 140
DECISION_QUESTION = 200
PROFILE_ADMIN_NOTE = 500
RISK_DISMISSAL_REASON = 200  # standing_risks.close_note
