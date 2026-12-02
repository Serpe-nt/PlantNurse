"""IDs (domain.md section 1): int NewTypes for table keys, strings for the few text identifiers."""

from __future__ import annotations

import secrets
from typing import Annotated, NewType

from pydantic import StringConstraints

MAX_ID = 2**53 - 1  # IDs are positive and fit a JSON number exactly

MemberId = NewType("MemberId", int)
InviteId = NewType("InviteId", int)
LocationId = NewType("LocationId", int)
RoomId = NewType("RoomId", int)
WindowId = NewType("WindowId", int)
PlantId = NewType("PlantId", int)
PlacementId = NewType("PlacementId", int)
BlobId = NewType("BlobId", int)
AttachmentId = NewType("AttachmentId", int)
CareEntryId = NewType("CareEntryId", int)
ReadingId = NewType("ReadingId", int)
EnvironmentEventId = NewType("EnvironmentEventId", int)
GrowthEntryId = NewType("GrowthEntryId", int)
HealthLogId = NewType("HealthLogId", int)
SymptomId = NewType("SymptomId", int)
DiagnosisId = NewType("DiagnosisId", int)
ComparisonId = NewType("ComparisonId", int)
NoteId = NewType("NoteId", int)
OccurrenceId = NewType("OccurrenceId", int)
DecisionId = NewType("DecisionId", int)
JobRunId = NewType("JobRunId", int)
NudgeId = NewType("NudgeId", int)
NudgePageId = NewType("NudgePageId", int)
DeliveryId = NewType("DeliveryId", int)
RiskId = NewType("RiskId", int)
ProtocolId = NewType("ProtocolId", int)
ProfileId = NewType("ProfileId", int)
AnalysisId = NewType("AnalysisId", int)
ConversationId = NewType("ConversationId", int)
ChatMessageId = NewType("ChatMessageId", int)
SuggestionId = NewType("SuggestionId", int)
AiCallId = NewType("AiCallId", int)
ArtAssetId = NewType("ArtAssetId", int)

BatchId = NewType("BatchId", str)  # 22 characters, base64url, from 16 random bytes
SpeciesKey = NewType("SpeciesKey", str)  # normalised name, see domain.md section 1
AssetKey = NewType("AssetKey", str)  # grammar in art.md

# Caller-supplied idempotency token; request models validate the pattern at the boundary.
OperationId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:.-]{1,64}$")]


def new_batch_id() -> BatchId:
    return BatchId(secrets.token_urlsafe(16))
