"""The role matrix of services.md, one function per permission.

`require_*` raise PermissionDenied(operation, actor_kind); `may_*` answer without raising (for the
"can I show this button" questions). Time windows are measured from the stored UTC instants.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from plantnurse.config import DEFAULTS
from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import ActorKind
from plantnurse.domain.errors import PermissionDenied
from plantnurse.domain.ids import MemberId

MEMBER_KINDS = (ActorKind.admin, ActorKind.helper)


def require_kinds(actor: Actor, operation: str, *kinds: ActorKind) -> None:
    if actor.kind not in kinds:
        raise PermissionDenied(operation, actor.kind)


def require_admin(actor: Actor, operation: str) -> None:
    require_kinds(actor, operation, ActorKind.admin)


def require_member(actor: Actor, operation: str) -> None:
    """Admin or helper: the people who may log care, record readings, add photos and notes."""
    require_kinds(actor, operation, *MEMBER_KINDS)


def require_system(actor: Actor, operation: str) -> None:
    require_kinds(actor, operation, ActorKind.system)


def require_admin_or_system(actor: Actor, operation: str) -> None:
    require_kinds(actor, operation, ActorKind.admin, ActorKind.system)


def require_own_member(actor: Actor, member_id: MemberId, operation: str) -> None:
    """Switches: a member changes only their own, the admin included."""
    require_member(actor, operation)
    if actor.member_id != member_id:
        raise PermissionDenied(operation, actor.kind)


def within(now: datetime, since: datetime, window: timedelta) -> bool:
    return now - since <= window


def may_edit_plant_facts(
    actor: Actor, added_by: MemberId, added_at: datetime, now: datetime
) -> bool:
    """The admin always; a helper only on a plant they added, within 24 hours of adding it."""
    if actor.kind is ActorKind.admin:
        return True
    return (
        actor.kind is ActorKind.helper
        and actor.member_id == added_by
        and within(now, added_at, DEFAULTS.adder_edit_window)
    )


def may_delete_photo(
    actor: Actor, uploader_id: MemberId, attached_at: datetime, now: datetime
) -> bool:
    """The admin always; a helper only their own upload, within 24 hours of upload."""
    if actor.kind is ActorKind.admin:
        return True
    return (
        actor.kind is ActorKind.helper
        and actor.member_id == uploader_id
        and within(now, attached_at, DEFAULTS.photo_delete_window)
    )


def may_link_photo(actor: Actor, uploader_id: MemberId) -> bool:
    return actor.kind is ActorKind.admin or (
        actor.kind is ActorKind.helper and actor.member_id == uploader_id
    )


def may_undo(actor: Actor, recorded_by: MemberId, recorded_at: datetime, now: datetime) -> bool:
    """Undo (T14): the admin anyone's, a helper their own, both within 10 minutes of recording."""
    if not within(now, recorded_at, DEFAULTS.undo_window):
        return False
    return actor.kind is ActorKind.admin or (
        actor.kind is ActorKind.helper and actor.member_id == recorded_by
    )


def may_cancel_occurrence(actor: Actor, *, follow_up: bool) -> bool:
    """Cancel (T14): the system and the admin always; a helper only a follow-up."""
    return actor.kind in (ActorKind.admin, ActorKind.system) or (
        actor.kind is ActorKind.helper and follow_up
    )


def may_release_claim(actor: Actor, claimant_id: MemberId | None) -> bool:
    """Release or answer a claim (T14): the claimant, or the admin."""
    return actor.kind is ActorKind.admin or (
        actor.kind is ActorKind.helper
        and claimant_id is not None
        and actor.member_id == claimant_id
    )
