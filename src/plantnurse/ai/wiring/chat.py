"""Registers T31: Chat, Router, the idle-session job and the conversation subscribers.

Other packages' protocols (services, engine) and T25's dossiers are resolved when a call is made: they
register after ai does, and wiring modules load in sorted name order.
"""

from __future__ import annotations

from datetime import datetime

from plantnurse.ai.chat import SqlChat
from plantnurse.ai.conversations import Conversations
from plantnurse.ai.dossier import Dossiers
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.guard_check import GuardChecker
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.router import SqlRouter
from plantnurse.ai.summarise import Summariser
from plantnurse.container import Container, Interval
from plantnurse.domain import events as ev
from plantnurse.domain.ai import Chat, Router
from plantnurse.domain.services import Users

IDLE_JOB_SECONDS = 600  # starting value (ai-routes.md 12): how often idle sessions are closed


def register(container: Container) -> None:
    ports = Ports(container.get, container.has)
    gateway = container.get(Gateway)
    conversations = Conversations(container.db, container.clock)

    def users() -> Users | None:
        return container.get(Users) if container.has(Users) else None

    chat = SqlChat(
        conversations=conversations,
        summariser=Summariser(
            conversations=conversations,
            gateway=gateway,
            ports=ports,
            clock=container.clock,
            users=users,
        ),
        guard_checker=GuardChecker(gateway),
        gateway=gateway,
        ports=ports,
        dossiers=lambda: container.get(Dossiers),
        users=users,
        clock=container.clock,
    )
    router = SqlRouter(
        gateway=gateway,
        ports=ports,
        ledger=lambda: container.get(Ledger),
        users=users,
        clock=container.clock,
    )
    container.provide(Chat, chat)
    container.provide(Router, router)

    async def close_idle(_now: datetime) -> None:
        await chat.close_idle_sessions()

    container.jobs.add("ai.close_idle_sessions", Interval(IDLE_JOB_SECONDS), (), close_idle)

    async def member_removed(event: ev.MemberRemovedEvent) -> None:
        await chat.end_member_sessions(event.member_id, purge=event.purge_conversations)

    async def purge_requested(event: ev.PurgeRequestedEvent) -> None:
        await chat.end_member_sessions(event.member_id, purge=True)

    async def photo_deleted(event: ev.PhotoDeletedEvent) -> None:
        await chat.photo_deleted(event.attachment_id)

    container.events.subscribe(ev.MemberRemovedEvent, "ai.member_removed", member_removed)
    container.events.subscribe(ev.PurgeRequestedEvent, "ai.purge_conversations", purge_requested)
    container.events.subscribe(ev.PhotoDeletedEvent, "ai.chat_photo_deleted", photo_deleted)
