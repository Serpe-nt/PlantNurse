"""FastAPI dependencies used by every route (web-api.md section 1.1)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, Request

from plantnurse.clock import Clock, local_date
from plantnurse.container import Container
from plantnurse.domain.actor import STRANGER, Actor, member_actor
from plantnurse.domain.enums import ActorKind
from plantnurse.domain.errors import NotFound, PermissionDenied
from plantnurse.domain.services import Household, Users
from plantnurse.web.auth import AuthError, init_data_from_header, validate_init_data
from plantnurse.web.constants import WRITE_METHODS
from plantnurse.web.dev_bypass import bypass_admits
from plantnurse.web.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


class NotAMember(Exception):
    """A 403 not_a_member: a stranger, or a member removed since the app was opened."""


@dataclass
class WebState:
    """What register() hangs on the FastAPI application."""

    container: Container
    limiter: RateLimiter


def state_of(request: Request) -> WebState:
    state: WebState = request.app.state.web
    return state


def _route(request: Request) -> str | None:
    return getattr(request.scope.get("route"), "path", None)


def provide[P](protocol: type[P]) -> Callable[[Request], P]:
    """Depends(provide(Inventory)) resolves container.get(Inventory) per request."""

    def dependency(request: Request) -> P:
        return state_of(request).container.get(protocol)

    return dependency


def clock(request: Request) -> Clock:
    return state_of(request).container.clock


async def local_today(request: Request) -> date:
    container = state_of(request).container
    zone = ZoneInfo(await container.get(Household).time_zone())
    return local_date(container.clock.now(), zone)


async def _authenticate(request: Request, state: WebState) -> Actor:
    container = state.container
    users = container.get(Users)
    header = request.headers.get("authorization")
    if header is None and bypass_admits(container.settings, request.scope):
        try:
            member = await users.admin()
        except NotFound:
            return STRANGER
        return member_actor(member.id, member.role)
    init_data = init_data_from_header(header)
    token = container.settings.telegram_bot_token.get_secret_value()
    telegram_user_id = validate_init_data(init_data, token, container.clock.now())
    return await users.resolve(telegram_user_id)


async def current_actor(request: Request) -> Actor:
    """Authenticate on every request (no session), check membership, apply the per-member limits."""
    state = state_of(request)
    now = state.container.clock.now()
    try:
        actor = await _authenticate(request, state)
    except AuthError as error:
        state.limiter.failed_auth(now)  # raises RateLimited (429) instead of the 401 over the limit
        logger.info("auth refused", extra={"reason": error.reason, "route": _route(request)})
        raise
    if actor.kind is ActorKind.none or actor.member_id is None:
        logger.info("auth refused", extra={"reason": "not_a_member", "route": _route(request)})
        raise NotAMember
    request.state.member_id = actor.member_id
    state.limiter.admit(actor.member_id, request.method in WRITE_METHODS, now)
    logger.debug("auth ok", extra={"member_id": actor.member_id, "route": _route(request)})
    return actor


def admin_only(operation: str) -> Callable[[Actor], Awaitable[Actor]]:
    """An inventory write is the admin's (web-api.md 12.3). Run as a dependency, this answers a helper
    403 before the body is validated or anything is looked up, so a helper learns nothing from a 404 or 422;
    operation is the name the service gives the same refusal."""

    async def dependency(actor: Annotated[Actor, Depends(current_actor)]) -> Actor:
        if not actor.is_admin:
            raise PermissionDenied(operation, actor.kind)
        return actor

    return dependency
