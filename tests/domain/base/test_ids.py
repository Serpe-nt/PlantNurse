"""IDs, the batch ID form and the OperationId pattern."""

from __future__ import annotations

import re

import pytest
from pydantic import BaseModel, ValidationError

from plantnurse.domain import ids, limits
from plantnurse.domain.ids import OperationId, new_batch_id


class Request(BaseModel):
    operation_id: OperationId


def test_batch_ids_are_22_url_safe_characters() -> None:
    values = {new_batch_id() for _ in range(50)}
    assert len(values) == 50
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{22}", v) for v in values)


@pytest.mark.parametrize("value", ["a", "A-z_0:9.", "x" * 64, "op:2026-12-02.1"])
def test_valid_operation_ids(value: str) -> None:
    assert Request(operation_id=value).operation_id == value


@pytest.mark.parametrize("value", ["", "x" * 65, "has space", "slash/", "émoji", "new\nline"])
def test_invalid_operation_ids(value: str) -> None:
    with pytest.raises(ValidationError):
        Request(operation_id=value)


def test_ids_are_ints_and_the_bound_is_json_safe() -> None:
    assert ids.PlantId(3) == 3
    assert ids.MAX_ID == 9007199254740991
    for name in ("MemberId", "InviteId", "ArtAssetId", "AiCallId", "ChatMessageId", "SuggestionId"):
        assert hasattr(ids, name)


def test_limits_are_the_contract_numbers() -> None:
    assert (limits.PLANT_NICKNAME, limits.ROOM_NAME, limits.MEMBER_DISPLAY_NAME) == (40, 40, 64)
    assert (limits.NOTE, limits.SYMPTOM_NOTE, limits.DECISION_REASON) == (2000, 500, 140)
    assert (limits.DECISION_QUESTION, limits.PROFILE_ADMIN_NOTE) == (200, 500)
    assert limits.RISK_DISMISSAL_REASON == 200
