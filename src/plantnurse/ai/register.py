"""register(container): the gateway, the ledger, the ledger queries, then every ai.wiring module."""

from __future__ import annotations

import importlib
import pkgutil
from types import ModuleType

from plantnurse.ai import wiring
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.ledger_queries import SqlLedgerQueries
from plantnurse.container import Container
from plantnurse.domain.ai import LedgerQueries
from plantnurse.domain.services import Household


def wiring_modules() -> tuple[ModuleType, ...]:
    """Every module of `ai.wiring`, in sorted name order."""
    infos = sorted(pkgutil.iter_modules(wiring.__path__), key=lambda info: info.name)
    return tuple(importlib.import_module(f"{wiring.__name__}.{info.name}") for info in infos)


def register(container: Container) -> None:
    async def household_zone() -> str:
        if container.has(Household):
            return await container.get(Household).time_zone()
        return container.settings.default_time_zone

    state = container.state_for("ai")
    ledger = Ledger(container.db, state, container.clock, household_zone)
    container.provide(Ledger, ledger)
    container.provide(Gateway, Gateway(container.ai_client, ledger, container.clock))
    container.provide(LedgerQueries, SqlLedgerQueries(container.db, state, container.clock))
    for module in wiring_modules():
        hook = getattr(module, "register", None)
        if hook is None:
            raise RuntimeError(f"ai wiring module {module.__name__} has no register(container)")
        hook(container)
