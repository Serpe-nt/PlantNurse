"""Users: invites, removal, switches (services.md Users)."""

from __future__ import annotations

import base64
import hashlib
import re
from datetime import timedelta
from typing import cast

import pytest
from sqlalchemy import select

from plantnurse.container import Database
from plantnurse.db.models.services import InviteRow, UserRow
from plantnurse.domain.actor import STRANGER, SYSTEM
from plantnurse.domain.enums import Language, NudgeSwitch, Role
from plantnurse.domain.errors import PermissionDenied, Refused
from plantnurse.domain.ids import MemberId, OccurrenceId
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.uow import Tx, UnitOfWork
from plantnurse.services.people.service import UsersService
from tests.services.conftest import World

MIN = timedelta(minutes=1)
HOUR = timedelta(hours=1)


async def test_invite_code_shape_and_storage(world: World) -> None:
    invite = await world.users.create_invite(world.admin)
    assert re.fullmatch(r"^[A-Za-z0-9_-]{22,59}$", invite.code)
    assert len(base64.urlsafe_b64decode(invite.code + "=" * (-len(invite.code) % 4))) >= 16
    assert len("inv_" + invite.code) < 60  # the whole start parameter
    async with world.uow.session() as session:
        row = (
            await session.execute(select(InviteRow).where(InviteRow.id == invite.invite_id))
        ).scalar_one()
    assert row.code_hash == hashlib.sha256(invite.code.encode()).hexdigest()
    assert invite.code not in (row.code_hash, str(row.created_at))
    other = await world.users.create_invite(world.admin)
    assert other.code != invite.code
    assert invite.expires_at == world.clock.now() + timedelta(hours=48)


async def test_a_code_works_once_and_for_48_hours(world: World) -> None:
    fresh = await world.users.create_invite(world.admin)
    late = await world.users.create_invite(world.admin)
    world.clock.advance(timedelta(hours=47, minutes=59))
    member = await world.users.redeem_invite(fresh.code, 555001, "Robin")
    assert member.role is Role.helper
    with pytest.raises(Refused) as used:
        await world.users.redeem_invite(fresh.code, 555002, "Sam")
    assert used.value.code == "used"
    world.clock.advance(2 * MIN)  # 48 h 01 min after creation
    with pytest.raises(Refused) as old:
        await world.users.redeem_invite(late.code, 555002, "Sam")
    assert old.value.code == "expired"
    assert await world.users.resolve(555002) == STRANGER


async def test_pending_list_has_only_unused_unexpired_unrevoked_invites(world: World) -> None:
    expired = await world.users.create_invite(world.admin)
    world.clock.advance(timedelta(hours=49))
    pending = await world.users.create_invite(world.admin)
    used = await world.users.create_invite(world.admin)
    revoked = await world.users.create_invite(world.admin)
    await world.users.redeem_invite(used.code, 555001, "Robin")
    await world.users.revoke_invite(world.admin, revoked.invite_id)
    listed = await world.users.pending_invites(world.admin)
    assert [i.id for i in listed] == [pending.invite_id]
    assert listed[0].created_at == world.clock.now()
    assert listed[0].expires_at == world.clock.now() + timedelta(hours=48)
    assert expired.invite_id not in [i.id for i in listed]
    with pytest.raises(Refused) as gone:
        await world.users.redeem_invite(revoked.code, 555002, "Kim")
    assert gone.value.code == "revoked"
    assert (await world.household.setup_status()).pending_invites == 1


async def test_only_the_admin_creates_lists_and_revokes(world: World) -> None:
    invite = await world.users.create_invite(world.admin)
    for actor in (world.helper, STRANGER, SYSTEM):
        with pytest.raises(PermissionDenied):
            await world.users.create_invite(actor)
        with pytest.raises(PermissionDenied):
            await world.users.pending_invites(actor)
        with pytest.raises(PermissionDenied):
            await world.users.revoke_invite(actor, invite.invite_id)


async def test_redeeming_with_a_long_name_is_refused_and_the_invite_stays_usable(
    world: World,
) -> None:
    invite = await world.users.create_invite(world.admin)
    with pytest.raises(Exception, match="too_long"):
        await world.users.redeem_invite(invite.code, 555001, "N" * 65)
    assert (await world.users.redeem_invite(invite.code, 555001, "Robin")).display_name == "Robin"


async def test_removal_runs_hooks_in_its_transaction_and_keeps_the_name(world: World) -> None:
    anna = MemberId(world.ids["anna"])
    seen: list[tuple[MemberId, bool]] = []

    async def release(tx: Tx, member_id: MemberId) -> list[OccurrenceId]:
        # inside the same transaction: the removal is already visible here
        row = await tx.session.get(UserRow, member_id)
        assert row is not None
        seen.append((member_id, row.removed_at is not None))
        return [OccurrenceId(11), OccurrenceId(5)]

    world.hooks.on_member_removed(release)
    before = await world.outbox_count()
    await world.users.remove_member(world.admin, anna, purge_conversations=True)
    assert seen == [(anna, True)]
    assert await world.users.resolve(100002) == STRANGER
    assert (await world.users.member(anna)).display_name == "Anna"
    assert (await world.users.member(anna)).removed_at == world.clock.now()
    assert await world.outbox_count() == before + 1
    (event,) = await world.events("member_removed")
    assert (event.member_id, event.telegram_user_id) == (anna, 100002)
    assert event.purge_conversations is True
    assert event.released_occurrence_ids == (5, 11)


async def test_a_failing_removal_hook_rolls_the_removal_back(world: World) -> None:
    anna = MemberId(world.ids["anna"])

    async def broken(tx: Tx, member_id: MemberId) -> list[OccurrenceId]:
        raise RuntimeError("claims could not be released")

    world.hooks.on_member_removed(broken)
    before = await world.outbox_count()
    with pytest.raises(RuntimeError, match="claims"):
        await world.users.remove_member(world.admin, anna, purge_conversations=False)
    assert (await world.users.resolve(100002)).kind.value == "helper"
    assert (await world.users.member(anna)).removed_at is None
    assert await world.outbox_count() == before


async def test_removal_without_hooks_and_the_admin_cannot_remove_themselves(world: World) -> None:
    admin_id = cast(MemberId, world.admin.member_id)
    with pytest.raises(Refused) as own:
        await world.users.remove_member(world.admin, admin_id, purge_conversations=False)
    assert own.value.code == "self"
    await world.users.remove_member(
        world.admin, MemberId(world.ids["anna"]), purge_conversations=False
    )
    (event,) = await world.events("member_removed")
    assert event.purge_conversations is False and event.released_occurrence_ids == ()
    with pytest.raises(Refused) as twice:
        await world.users.remove_member(
            world.admin, MemberId(world.ids["anna"]), purge_conversations=False
        )
    assert twice.value.code == "not_active"


async def test_purge_request_only_writes_its_event(world: World) -> None:
    anna = MemberId(world.ids["anna"])
    await world.users.request_conversation_purge(world.admin, anna)
    (event,) = await world.events("purge_requested")
    assert event.member_id == anna
    assert (await world.users.member(anna)).removed_at is None  # nothing else changed


async def test_switches_recipients_and_eligibility(world: World) -> None:
    anna = MemberId(world.ids["anna"])
    await world.users.set_switches(world.helper, anna, care_messages=False)
    care = await world.users.recipients(NudgeSwitch.care_messages)
    assert [m.id for m in care] == [world.admin.member_id]
    urgent = await world.users.recipients(NudgeSwitch.urgent_alerts)
    assert [m.id for m in urgent] == [world.admin.member_id, anna]  # still in, stable order
    assert not await world.users.is_eligible(anna, NudgeSwitch.care_messages)
    assert await world.users.is_eligible(anna, NudgeSwitch.urgent_alerts)
    await world.users.remove_member(world.admin, anna, purge_conversations=False)
    for switch in NudgeSwitch:
        assert not await world.users.is_eligible(anna, switch)
    assert [m.id for m in await world.users.recipients(NudgeSwitch.urgent_alerts)] == [
        world.admin.member_id
    ]


async def test_new_members_start_with_both_switches_on(world: World) -> None:
    invite = await world.users.create_invite(world.admin)
    member = await world.users.redeem_invite(invite.code, 555001, "Robin")
    assert member.care_messages_on and member.urgent_alerts_on


async def test_ensure_admin_moves_the_role_to_the_configured_user(world: World) -> None:
    updated_before = len(await world.events("member_updated"))
    other = await world.users.ensure_admin(777001)  # ADMIN_USER_ID changed between starts
    assert other.role is Role.admin
    assert (await world.users.admin()).id == other.id
    old = await world.users.member(cast(MemberId, world.admin.member_id))
    assert old.role is Role.helper
    assert (await world.events("member_joined"))[-1].member_id == other.id
    # the join, plus a member_updated for the demoted admin (services.md Users 3)
    updated = (await world.events("member_updated"))[updated_before:]
    assert [e.member_id for e in updated] == [world.admin.member_id]


async def test_touch_profile_is_silent_when_nothing_changed(world: World) -> None:
    before = await world.outbox_count()
    await world.users.touch_profile(100001, "Alex")
    await world.users.touch_profile(424242, "Nobody")
    assert await world.outbox_count() == before
    await world.users.touch_profile(100001, "Alexander")
    assert await world.outbox_count() == before + 1


async def test_language_survives_a_restart_of_the_services(world: World) -> None:
    updated = await world.users.set_language(world.helper, Language.uk)
    assert updated.language is Language.uk
    assert (await world.users.set_language(world.admin, Language.en)).language is Language.en
    db = Database(world.settings)  # a fresh connection and a fresh service: nothing cached
    try:
        again = UsersService(UnitOfWork(db, world.clock), LifecycleHooks())
        assert (await again.member(cast(MemberId, world.helper.member_id))).language is Language.uk
        assert {m.language for m in await again.members()} == {Language.uk, Language.en}
    finally:
        await db.close()
