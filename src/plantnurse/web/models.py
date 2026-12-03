"""Response models shared by the web package (web-api.md section 9). T24 and T33 import these."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from plantnurse.domain.enums import PlantStatus
from plantnurse.domain.ids import MemberId, PlantId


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
