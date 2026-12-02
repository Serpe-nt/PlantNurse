"""The Actor every mutating service method takes (domain.md section 3)."""

from __future__ import annotations

from dataclasses import dataclass

from plantnurse.domain.enums import ActorKind, Role
from plantnurse.domain.ids import MemberId


@dataclass(frozen=True)
class Actor:
    kind: ActorKind
    member_id: MemberId | None  # None for system and none

    def __post_init__(self) -> None:
        is_member = self.kind in (ActorKind.admin, ActorKind.helper)
        if is_member != (self.member_id is not None):
            raise ValueError("a member actor needs a member ID; system and stranger have none")

    @property
    def can_log_care(self) -> bool:
        """True only for admin and helper; the system actor never logs care or a reading."""
        return self.kind in (ActorKind.admin, ActorKind.helper)

    @property
    def is_admin(self) -> bool:
        return self.kind is ActorKind.admin


SYSTEM = Actor(ActorKind.system, None)
STRANGER = Actor(ActorKind.none, None)


def member_actor(member_id: MemberId, role: Role) -> Actor:
    return Actor(ActorKind(role.value), member_id)
