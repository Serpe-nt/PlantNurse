"""Typed errors (domain.md section 4).

Each carries its fields as attributes. The message names the fields and nothing else: no user text,
no secrets (Refused.detail and Conflict.current stay out of the message).
"""

from __future__ import annotations

from plantnurse.domain.enums import ActorKind, UnavailableReason


class PlantNurseError(Exception):
    pass


class PermissionDenied(PlantNurseError):
    def __init__(self, operation: str, actor_kind: ActorKind) -> None:
        super().__init__(f"permission denied: {operation} for {actor_kind.value}")
        self.operation = operation
        self.actor_kind = actor_kind


class NotFound(PlantNurseError):
    def __init__(self, entity: str, id: object) -> None:
        super().__init__(f"not found: {entity} {id}")
        self.entity = entity
        self.id = id


class ValidationFailed(PlantNurseError):
    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"validation failed: {field} {reason}")
        self.field = field
        self.reason = reason  # a fixed snake_case code, never user text


class Conflict(PlantNurseError):
    def __init__(self, reason: str, current: object | None = None) -> None:
        super().__init__(f"conflict: {reason}")
        self.reason = reason
        self.current = current  # the current state the caller should show


class Refused(PlantNurseError):
    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(f"refused: {code}")
        self.code = code  # a fixed snake_case code listed per method
        self.detail = detail


class NotAvailable(PlantNurseError):
    def __init__(self, reason: UnavailableReason) -> None:
        super().__init__(f"not available: {reason.value}")
        self.reason = reason


class AIError(PlantNurseError):
    pass


class AIUnavailable(AIError):
    """Transient: connection, timeout, 429, 5xx after the SDK's retries, or the client is marked down."""


class AIRequestRejected(AIError):
    """Any 4xx other than 429 after the SDK's retries."""
