"""Actor: the system actor can never log care or a reading."""

from __future__ import annotations

import pytest

from plantnurse.domain.actor import STRANGER, SYSTEM, Actor, member_actor
from plantnurse.domain.enums import ActorKind, Role
from plantnurse.domain.ids import MemberId


def test_member_actors_follow_their_role() -> None:
    admin = member_actor(MemberId(1), Role.admin)
    helper = member_actor(MemberId(2), Role.helper)
    assert (admin.kind, admin.member_id, admin.is_admin, admin.can_log_care) == (
        ActorKind.admin,
        1,
        True,
        True,
    )
    assert (helper.kind, helper.is_admin, helper.can_log_care) == (ActorKind.helper, False, True)


@pytest.mark.parametrize("actor", [SYSTEM, STRANGER])
def test_system_and_stranger_cannot_log_care(actor: Actor) -> None:
    assert actor.can_log_care is False
    assert actor.is_admin is False
    assert actor.member_id is None


def test_kinds_of_the_constants() -> None:
    assert SYSTEM.kind is ActorKind.system
    assert STRANGER.kind is ActorKind.none


def test_member_id_matches_the_kind() -> None:
    with pytest.raises(ValueError, match="member"):
        Actor(ActorKind.admin, None)
    with pytest.raises(ValueError, match="member"):
        Actor(ActorKind.system, MemberId(1))


def test_actor_is_frozen_and_hashable() -> None:
    assert member_actor(MemberId(1), Role.admin) == member_actor(MemberId(1), Role.admin)
    assert len({SYSTEM, SYSTEM}) == 1
    with pytest.raises(AttributeError):
        SYSTEM.kind = ActorKind.admin  # type: ignore[misc]
