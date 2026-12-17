"""The urgent-alert and admin-notice entry points (nudges.md section 4): UrgentAlerts, AdminNotices."""

from __future__ import annotations

import re

from plantnurse.container import Container
from plantnurse.domain.enums import (
    AdminNoticeKind,
    NudgeKind,
    NudgeSwitch,
    UrgentAlertKind,
)
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import MemberId, PlantId
from plantnurse.domain.nudges import (
    KEY_PATTERN,
    AdminNoticeContent,
    AlertPayload,
    NewNudge,
    NoticePayload,
    Nudge,
    UrgentAlertContent,
)
from plantnurse.domain.services import Inventory, Users
from plantnurse.engine.nudge_planning.store import NudgeStoreImpl
from plantnurse.engine.nudge_planning.times import load_rules

_KEY = re.compile(KEY_PATTERN)
MAX_KEY = 180  # so the prefixed idempotency key still fits the 200 characters of KEY_PATTERN


def _check_key(key: str) -> None:
    if not _KEY.fullmatch(key) or len(key) > MAX_KEY:
        raise ValidationFailed("key", "format")


async def _recipients(container: Container, switch: NudgeSwitch) -> tuple[MemberId, ...]:
    return tuple(sorted(m.id for m in await container.get(Users).recipients(switch)))


class UrgentAlertsImpl:
    def __init__(self, container: Container, store: NudgeStoreImpl) -> None:
        self._c = container
        self._store = store

    async def raise_alert(
        self, key: str, kind: UrgentAlertKind, plant_ids: tuple[PlantId, ...], payload: AlertPayload
    ) -> Nudge:
        _check_key(key)
        if not plant_ids:
            raise ValidationFailed("plant_ids", "empty")
        if len(set(plant_ids)) != len(plant_ids):
            raise ValidationFailed("plant_ids", "duplicate")
        if payload.kind is not kind:
            raise ValidationFailed("payload", "kind_mismatch")
        for plant in plant_ids:
            await self._c.get(Inventory).plant(plant)  # NotFound
        now = self._c.clock.now()
        rules = await load_rules(self._c)
        # A frost alert goes out at once at any hour; every other alert waits for quiet hours to end.
        release_at = now if kind is UrgentAlertKind.frost else rules.quiet_end_after(now)
        return await self._store.create(
            NewNudge(
                kind=NudgeKind.urgent_alert,
                local_date=rules.date_of(now),
                idempotency_key=f"urgent_alert:{key}",
                # one plant only: plant_id cascades on purge, so a multi-plant alert must outlive any one plant
                plant_id=plant_ids[0] if len(plant_ids) == 1 else None,
                content=UrgentAlertContent(
                    key=key, plant_ids=plant_ids, payload=payload, raised_at=now
                ),
                release_at=release_at,
                recipients=await _recipients(self._c, NudgeSwitch.urgent_alerts),
            )
        )


class AdminNoticesImpl:
    def __init__(self, container: Container, store: NudgeStoreImpl) -> None:
        self._c = container
        self._store = store

    async def notice(self, key: str, kind: AdminNoticeKind, payload: NoticePayload) -> Nudge:
        _check_key(key)
        if payload.kind is not kind:
            raise ValidationFailed("payload", "kind_mismatch")
        now = self._c.clock.now()
        rules = await load_rules(self._c)
        return await self._store.create(
            NewNudge(
                kind=NudgeKind.admin_notice,
                local_date=rules.date_of(now),
                idempotency_key=f"admin_notice:{key}",
                plant_id=None,
                content=AdminNoticeContent(key=key, payload=payload, raised_at=now),
                release_at=rules.quiet_end_after(now),
                recipients=await _recipients(self._c, NudgeSwitch.always_on),
            )
        )
