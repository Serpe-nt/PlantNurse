"""Services: the rule-enforcing layer over the database (docs/contracts/services.md).

T10 builds Users, Household, Inventory, Photos and MessageMap and the shared core
(`services.common`: role checks, unit of work, plant-row helpers, lifecycle hooks). T14 adds
Care, Health, Notes and Tasks as `services.care_tasks`, which `register` finds and registers.
"""

from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime
from typing import TYPE_CHECKING

from plantnurse.container import Daily
from plantnurse.domain.services import Household, Inventory, MessageMap, Photos, Users
from plantnurse.services.common.constants import PHOTO_CLEANUP_AT
from plantnurse.services.common.hooks import LifecycleHooks
from plantnurse.services.common.uow import UnitOfWork, read_scope, read_session

__all__ = ["read_scope", "read_session", "register"]
from plantnurse.services.household.service import HouseholdService
from plantnurse.services.inventory.service import InventoryService
from plantnurse.services.message_map.service import MessageMapService
from plantnurse.services.people.service import UsersService
from plantnurse.services.photos.service import PhotosService

if TYPE_CHECKING:
    from plantnurse.container import Container

CARE_TASKS = (
    "plantnurse.services.care_tasks"  # T14's half, found by sub-module discovery (app.md 2.4)
)


def register(container: Container) -> None:
    """Provide the T10 protocols, the lifecycle hooks T14 plugs into, the startup step and the
    photo clean-up job; then register `services.care_tasks` when it exists."""
    settings = container.settings
    uow = UnitOfWork(container.db, container.clock)
    hooks = LifecycleHooks()
    users = UsersService(uow, hooks)
    household = HouseholdService(uow, settings.default_time_zone)
    photos = PhotosService(uow, settings.photos_dir)
    container.provide(LifecycleHooks, hooks)
    container.provide(Users, users)
    container.provide(Household, household)
    container.provide(Inventory, InventoryService(uow, hooks, settings.photos_dir))
    container.provide(Photos, photos)
    container.provide(MessageMap, MessageMapService(uow))

    async def startup() -> None:
        await household.ensure_row()
        await users.ensure_admin(settings.admin_user_id)  # ADMIN_USER_ID is read on every start

    async def photo_cleanup(now: datetime) -> None:
        await photos.cleanup_unlinked()

    container.on_startup(startup)
    container.jobs.add("services.photo_cleanup", Daily(PHOTO_CLEANUP_AT), (), photo_cleanup)

    if importlib.util.find_spec(CARE_TASKS) is not None:
        importlib.import_module(CARE_TASKS).register(container)
