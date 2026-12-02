"""Every table model, one module per owning package. Importing this registers them all."""

from plantnurse.db.models import ai, art, bot, care, core, engine, render, services, weather
from plantnurse.db.models.base import Base
from plantnurse.db.models.core import OutboxDeliveryRow, OutboxRow, PackageStateRow

__all__ = [
    "Base",
    "OutboxDeliveryRow",
    "OutboxRow",
    "PackageStateRow",
    "ai",
    "art",
    "bot",
    "care",
    "core",
    "engine",
    "render",
    "services",
    "weather",
]
