"""Response models shared by the web package (web-api.md section 9). T24 and T33 import these."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from plantnurse.domain.enums import PlantStatus
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.web.constants import MAX_DB_INT

# Every integer id or revision in a path, query or body (web-api.md section 7 rule 5); 422 outside.
ID_BOUND = Field(ge=1, le=MAX_DB_INT)
BoundedId = Annotated[int, ID_BOUND]
# A revision may be 0: a plant's care_state_revision starts there (domain.md plants).
REVISION_BOUND = Field(ge=0, le=MAX_DB_INT)


class MemberRef(BaseModel):
    """A member as shown to another member; a removed member keeps their name."""

    model_config = ConfigDict(frozen=True)

    member_id: MemberId
    display_name: str


class PlantRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    plant_id: PlantId
    nickname: str
    status: PlantStatus
