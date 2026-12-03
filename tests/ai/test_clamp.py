"""Acceptance 7 (clamp half): values outside their range are clamped in code and counted."""

from __future__ import annotations

from plantnurse.ai.clamp import Clamps, cut_at_word


def test_number_clamps_and_counts() -> None:
    c = Clamps()
    assert c.number("confidence", 1.7, 0.0, 1.0) == 1.0
    assert c.number("confidence", 0.4, 0.0, 1.0) == 0.4
    assert c.number("due_in_days", 0, 1, 30) == 1
    assert c.result() == ("confidence", "due_in_days")


def test_text_cut_at_a_word_with_an_ellipsis() -> None:
    assert cut_at_word("one two three four", 12) == "one two…"
    assert len(cut_at_word("x" * 50, 10)) == 10
    c = Clamps()
    assert c.text("summary", "short", 10) == "short"
    assert c.result() == ()
    assert c.text("summary", "word " * 20, 20).endswith("…")
    assert c.result() == ("summary",)


def test_keep_limits_a_tuple_and_note_records_a_manual_clamp() -> None:
    c = Clamps()
    assert c.keep("causes", (1, 2, 3, 4, 5, 6), 5) == (1, 2, 3, 4, 5)
    assert c.keep("causes", (1,), 5) == (1,)
    c.note("candidates")
    assert c.result() == ("causes", "candidates")
