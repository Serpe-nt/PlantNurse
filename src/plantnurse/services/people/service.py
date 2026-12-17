"""Users: who is in the household, invites, nudge switches and removal (services.md Users)."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.config import DEFAULTS
from plantnurse.db.models.services import InviteRow, UserRow
from plantnurse.domain import events as ev
from plantnurse.domain import limits
from plantnurse.domain.actor import STRANGER, Actor, member_actor
from plantnurse.domain.enums import Language, NudgeSwitch, Role
from plantnurse.domain.errors import NotFound, PermissionDenied, Refused, ValidationFailed
from plantnurse.domain.ids import InviteId, MemberId
from plantnurse.domain.services import Invite, Member, NewInvite
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.permissions import require_admin, require_member, require_own_member
from plantnurse.services.common.uow import Tx, UnitOfWork
from plantnurse.services.people.invites import code_hash, new_code


def member_of(row: UserRow) -> Member:
    return Member(
        id=MemberId(row.id),
        telegram_user_id=row.telegram_user_id,
        display_name=row.display_name,
        role=row.role,
        care_messages_on=row.care_messages_on,
        urgent_alerts_on=row.urgent_alerts_on,
        joined_at=row.joined_at,
        removed_at=row.removed_at,
        language=row.language,
    )


def _switch_on(row: UserRow, switch: NudgeSwitch) -> bool:
    if row.removed_at is not None:
        return False
    if switch is NudgeSwitch.always_on:
        return row.role is Role.admin  # admin notices ignore switches and go to the admin only
    return row.care_messages_on if switch is NudgeSwitch.care_messages else row.urgent_alerts_on


class UsersService:
    def __init__(self, uow: UnitOfWork, hooks: LifecycleHooks) -> None:
        self._uow = uow
        self._hooks = hooks

    # -- reads -----------------------------------------------------------------------------------

    async def _by_telegram_id(self, session: AsyncSession, telegram_user_id: int) -> UserRow | None:
        stmt = select(UserRow).where(UserRow.telegram_user_id == telegram_user_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def resolve(self, telegram_user_id: int) -> Actor:
        async with self._uow.session() as session:
            row = await self._by_telegram_id(session, telegram_user_id)
        if row is None or row.removed_at is not None:
            return STRANGER
        return member_actor(MemberId(row.id), row.role)

    async def member(self, member_id: MemberId) -> Member:
        async with self._uow.session() as session:
            row = await session.get(UserRow, member_id)
        if row is None:
            raise NotFound("member", member_id)
        return member_of(row)

    async def member_by_telegram_id(self, telegram_user_id: int) -> Member | None:
        async with self._uow.session() as session:
            row = await self._by_telegram_id(session, telegram_user_id)
        return None if row is None else member_of(row)

    async def members(self, *, include_removed: bool = False) -> tuple[Member, ...]:
        stmt = select(UserRow).order_by(UserRow.id)
        if not include_removed:
            stmt = stmt.where(UserRow.removed_at.is_(None))
        async with self._uow.session() as session:
            rows = (await session.execute(stmt)).scalars().all()
        return tuple(member_of(r) for r in rows)

    async def admin(self) -> Member:
        stmt = (
            select(UserRow)
            .where(UserRow.role == Role.admin, UserRow.removed_at.is_(None))
            .order_by(UserRow.id)
        )
        async with self._uow.session() as session:
            row = (await session.execute(stmt)).scalars().first()
        if row is None:
            raise NotFound("member", "admin")
        return member_of(row)

    # -- startup and profile ---------------------------------------------------------------------

    async def ensure_admin(self, telegram_user_id: int) -> Member:
        """Called at every start with ADMIN_USER_ID: that user is the one admin."""
        async with self._uow.transaction() as tx:
            row = await self._by_telegram_id(tx.session, telegram_user_id)
            if row is None:
                row = UserRow(
                    telegram_user_id=telegram_user_id,
                    display_name="Admin",
                    role=Role.admin,
                    care_messages_on=True,
                    urgent_alerts_on=True,
                    joined_at=tx.now,
                )
                tx.session.add(row)
                await tx.session.flush()
                await self._demote_other_admins(tx, row.id)
                await tx.emit(ev.MemberJoinedEvent, member_id=row.id, role=Role.admin)
            elif row.role is not Role.admin or row.removed_at is not None:
                row.role = Role.admin
                row.removed_at = None
                row.removed_by = None
                await tx.session.flush()
                await self._demote_other_admins(tx, row.id)
                await tx.emit(ev.MemberUpdatedEvent, member_id=row.id)
            else:
                tx.no_event()
            return member_of(row)

    async def _demote_other_admins(self, tx: Tx, admin_id: int) -> None:
        stmt = select(UserRow).where(UserRow.role == Role.admin, UserRow.id != admin_id)
        for other in (await tx.session.execute(stmt)).scalars():
            other.role = Role.helper
            await tx.session.flush()
            tx.expected_events += 1  # one more event than the promotion's own
            await tx.emit(ev.MemberUpdatedEvent, member_id=other.id)  # services.md Users 3

    async def touch_profile(self, telegram_user_id: int, display_name: str) -> None:
        name = display_name[: limits.MEMBER_DISPLAY_NAME]
        async with self._uow.transaction() as tx:
            row = await self._by_telegram_id(tx.session, telegram_user_id)
            if row is None or row.removed_at is not None or row.display_name == name:
                tx.no_event()
                return
            row.display_name = name
            await tx.session.flush()
            await tx.emit(ev.MemberUpdatedEvent, member_id=row.id)

    # -- invites ---------------------------------------------------------------------------------

    async def create_invite(self, actor: Actor) -> NewInvite:
        require_admin(actor, "create_invite")
        assert actor.member_id is not None
        code = new_code()
        async with self._uow.transaction() as tx:
            row = InviteRow(
                code_hash=code_hash(code),
                created_by=actor.member_id,
                created_at=tx.now,
                expires_at=tx.now + DEFAULTS.invite_ttl,
            )
            tx.session.add(row)
            await tx.session.flush()
            await tx.emit(ev.InviteCreatedEvent, invite_id=row.id)
            return NewInvite(invite_id=InviteId(row.id), code=code, expires_at=row.expires_at)

    async def pending_invites(self, actor: Actor) -> tuple[Invite, ...]:
        require_admin(actor, "pending_invites")
        now = self._uow.clock.now()
        stmt = (
            select(InviteRow)
            .where(
                InviteRow.used_at.is_(None),
                InviteRow.revoked_at.is_(None),
                InviteRow.expires_at > now,
            )
            .order_by(InviteRow.id)
        )
        async with self._uow.session() as session:
            rows = (await session.execute(stmt)).scalars().all()
        return tuple(_invite_of(r) for r in rows)

    async def revoke_invite(self, actor: Actor, invite_id: InviteId) -> None:
        require_admin(actor, "revoke_invite")
        assert actor.member_id is not None
        async with self._uow.transaction() as tx:
            row = await tx.session.get(InviteRow, invite_id)
            if row is None:
                raise NotFound("invite", invite_id)
            if row.used_at is not None or row.revoked_at is not None or row.expires_at <= tx.now:
                raise Refused("not_pending")
            row.revoked_at = tx.now
            row.revoked_by = actor.member_id
            await tx.session.flush()
            await tx.emit(ev.InviteRevokedEvent, invite_id=invite_id)

    async def redeem_invite(self, code: str, telegram_user_id: int, display_name: str) -> Member:
        if len(display_name) > limits.MEMBER_DISPLAY_NAME:
            raise ValidationFailed("display_name", "too_long")
        async with self._uow.transaction() as tx:
            stmt = select(InviteRow).where(InviteRow.code_hash == code_hash(code))
            invite = (await tx.session.execute(stmt)).scalar_one_or_none()
            if invite is None:
                raise Refused("unknown")
            if invite.used_at is not None:
                raise Refused("used")
            if invite.revoked_at is not None:
                raise Refused("revoked")
            if invite.expires_at <= tx.now:
                raise Refused("expired")
            row = await self._by_telegram_id(tx.session, telegram_user_id)
            if row is not None and row.removed_at is None:
                raise Refused("already_member")  # the invite stays unused
            if row is None:
                row = UserRow(
                    telegram_user_id=telegram_user_id,
                    display_name=display_name,
                    role=Role.helper,
                    care_messages_on=True,
                    urgent_alerts_on=True,
                    joined_at=tx.now,
                )
                tx.session.add(row)
            else:  # a removed member rejoins: the same row, reactivated as a helper
                row.role = Role.helper
                row.removed_at = None
                row.removed_by = None
                row.display_name = display_name
                row.joined_at = tx.now
            await tx.session.flush()
            invite.used_at = tx.now
            invite.used_by = row.id
            await tx.session.flush()
            await tx.emit(ev.MemberJoinedEvent, member_id=row.id, role=Role.helper)
            return member_of(row)

    # -- removal and purge -----------------------------------------------------------------------

    async def remove_member(
        self, actor: Actor, member_id: MemberId, *, purge_conversations: bool
    ) -> None:
        require_admin(actor, "remove_member")
        async with self._uow.transaction() as tx:
            row = await tx.session.get(UserRow, member_id)
            if row is None:
                raise NotFound("member", member_id)
            if member_id == actor.member_id:
                raise Refused("self")
            if row.removed_at is not None:
                raise Refused("not_active")
            row.removed_at = tx.now
            row.removed_by = actor.member_id
            await tx.session.flush()
            released = await self._hooks.run_member_removed(tx, member_id)
            await tx.emit(
                ev.MemberRemovedEvent,
                member_id=member_id,
                telegram_user_id=row.telegram_user_id,
                purge_conversations=purge_conversations,
                released_occurrence_ids=released,
            )

    async def request_conversation_purge(self, actor: Actor, member_id: MemberId) -> None:
        require_admin(actor, "request_conversation_purge")
        async with self._uow.transaction() as tx:
            if await tx.session.get(UserRow, member_id) is None:
                raise NotFound("member", member_id)
            await tx.emit(ev.PurgeRequestedEvent, member_id=member_id)

    # -- nudge switches --------------------------------------------------------------------------

    async def set_switches(
        self,
        actor: Actor,
        member_id: MemberId,
        *,
        care_messages: bool | None = None,
        urgent_alerts: bool | None = None,
    ) -> Member:
        require_own_member(actor, member_id, "set_switches")
        async with self._uow.transaction() as tx:
            row = await tx.session.get(UserRow, member_id)
            if row is None or row.removed_at is not None:
                raise NotFound("member", member_id)
            if care_messages is not None:
                row.care_messages_on = care_messages
            if urgent_alerts is not None:
                row.urgent_alerts_on = urgent_alerts
            await tx.session.flush()
            await tx.emit(
                ev.SwitchesChangedEvent,
                member_id=member_id,
                care_messages_on=row.care_messages_on,
                urgent_alerts_on=row.urgent_alerts_on,
            )
            return member_of(row)

    async def set_language(self, actor: Actor, language: Language) -> Member:
        require_member(actor, "set_language")
        if actor.member_id is None:
            raise PermissionDenied("set_language", actor.kind)
        async with self._uow.transaction() as tx:
            row = await tx.session.get(UserRow, actor.member_id)
            if row is None or row.removed_at is not None:
                raise NotFound("member", actor.member_id)
            if row.language is language:
                tx.no_event()
                return member_of(row)
            row.language = language
            await tx.session.flush()
            await tx.emit(ev.MemberUpdatedEvent, member_id=row.id)
            return member_of(row)

    async def recipients(self, switch: NudgeSwitch) -> tuple[Member, ...]:
        rows = await self._active_rows()
        return tuple(member_of(r) for r in rows if _switch_on(r, switch))

    async def is_eligible(self, member_id: MemberId, switch: NudgeSwitch) -> bool:
        async with self._uow.session() as session:
            row = await session.get(UserRow, member_id)
        return row is not None and row.removed_at is None and _switch_on(row, switch)

    async def _active_rows(self) -> Sequence[UserRow]:
        stmt = select(UserRow).where(UserRow.removed_at.is_(None)).order_by(UserRow.id)
        async with self._uow.session() as session:
            return (await session.execute(stmt)).scalars().all()


def _invite_of(row: InviteRow) -> Invite:
    return Invite(
        id=InviteId(row.id),
        created_by=MemberId(row.created_by),
        created_at=row.created_at,
        expires_at=row.expires_at,
    )
