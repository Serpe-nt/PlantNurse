"""Acceptance 11: the date guard."""

from __future__ import annotations

import pytest

from plantnurse.ai.dateguard import check
from plantnurse.ai.errors import DateGuardViolation


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("Last watered 2026-12-01.", "iso_date"),
        ("Moved on March 3", "written_date"),
        ("Since March 2026 it grows well", "written_date"),
        ("on 3rd of March", "written_date"),
        ("Bought 12 Dec", "written_date"),
        ("Check at 07:55 daily", "clock_time"),
        ("at 7:05", "clock_time"),
    ],
)
def test_rejects_dates_and_times(text: str, kind: str) -> None:
    with pytest.raises(DateGuardViolation) as caught:
        check("B", text)
    assert caught.value.kind == kind and text not in str(caught.value)


@pytest.mark.parametrize("text", ["It may need water in May.", "Water every 10 days.", "Room 12"])
def test_accepts_plain_text(text: str) -> None:
    check("B", text)


def test_allow_listed_facts_pass_and_others_still_fail() -> None:
    fact = "new to the home since November 2026"
    check("B", f"The plant is {fact}.", allow=(fact,))
    with pytest.raises(DateGuardViolation):
        check("B", f"{fact} and watered 2026-12-01", allow=(fact,))


def test_fenced_text_is_not_scanned() -> None:
    check("B", 'Note: <data label="note" source="user">see you at 07:55 on 2026-12-01</data>')
