"""GET /api/me (web-api.md section 10.1)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import Language, Role
from plantnurse.domain.services import Household, Users
from plantnurse.web.deps import current_actor, local_today, provide
from plantnurse.web.models import MemberRef

router = APIRouter()


class MeOut(BaseModel):
    model_config = ConfigDict(frozen=True)

    member: MemberRef
    role: Role
    is_admin: bool
    time_zone: str  # Household.time_zone()
    today: date  # household-local date by the injected clock
    language: Language  # the member's language; the Mini App follows it (i18n.md section 6)


@router.get("/api/me")
async def me(
    actor: Annotated[Actor, Depends(current_actor)],
    users: Annotated[Users, Depends(provide(Users))],
    household: Annotated[Household, Depends(provide(Household))],
    today: Annotated[date, Depends(local_today)],
) -> MeOut:
    assert actor.member_id is not None  # current_actor admits members only
    member = await users.member(actor.member_id)
    return MeOut(
        member=MemberRef(member_id=member.id, display_name=member.display_name),
        role=member.role,
        is_admin=actor.is_admin,
        time_zone=await household.time_zone(),
        today=today,
        language=member.language,
    )
