"""Errors carry their fields and a message that names them and nothing else."""

from __future__ import annotations

from plantnurse.domain.enums import ActorKind, UnavailableReason
from plantnurse.domain.errors import (
    AIError,
    AIRequestRejected,
    AIUnavailable,
    Conflict,
    NotAvailable,
    NotFound,
    PermissionDenied,
    PlantNurseError,
    Refused,
    ValidationFailed,
)


def test_fields_and_messages() -> None:
    denied = PermissionDenied("Care.log_care", ActorKind.system)
    assert (denied.operation, denied.actor_kind) == ("Care.log_care", ActorKind.system)
    assert str(denied) == "permission denied: Care.log_care for system"
    missing = NotFound("plant", 7)
    assert (missing.entity, missing.id, str(missing)) == ("plant", 7, "not found: plant 7")
    invalid = ValidationFailed("check_kind", "not_for_medium")
    assert (invalid.field, invalid.reason) == ("check_kind", "not_for_medium")
    assert str(invalid) == "validation failed: check_kind not_for_medium"
    unavailable = NotAvailable(UnavailableReason.no_location)
    assert unavailable.reason is UnavailableReason.no_location


def test_conflict_and_refused_keep_extra_text_out_of_the_message() -> None:
    conflict = Conflict("already_done", current={"secret": "user text"})
    assert conflict.current == {"secret": "user text"}
    assert "user text" not in str(conflict)
    refused = Refused("one_level_at_a_time", detail="some detail")
    assert (refused.code, refused.detail) == ("one_level_at_a_time", "some detail")
    assert str(refused) == "refused: one_level_at_a_time"
    assert Refused("x").detail is None
    assert Conflict("y").current is None


def test_hierarchy() -> None:
    for error in (PermissionDenied, NotFound, ValidationFailed, Conflict, Refused, NotAvailable):
        assert issubclass(error, PlantNurseError)
    assert issubclass(AIError, PlantNurseError)
    assert issubclass(AIUnavailable, AIError)
    assert issubclass(AIRequestRejected, AIError)
    assert not issubclass(AIUnavailable, AIRequestRejected)
