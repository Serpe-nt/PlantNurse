"""The HTML helpers: closing a partial draft, clipping, and splitting at paragraph boundaries."""

from __future__ import annotations

from plantnurse.bot.chat.handlers import cut_note
from plantnurse.bot.chat.htmlsplit import clip_html, close_html, split_html
from plantnurse.bot.ui.text import rendered_length
from tests.bot.chat.conftest import assert_valid_html


def test_a_partial_draft_is_closed_and_loses_an_unfinished_tag_or_entity() -> None:
    assert close_html("<b>hi <i>there") == "<b>hi <i>there</i></b>"
    assert close_html("a <b") == "a"
    assert close_html("fish &am") == "fish"
    assert close_html("fish &amp; chips") == "fish &amp; chips"


def test_clip_counts_rendered_units_not_markup() -> None:
    assert clip_html("<b>abcdef</b>", 3) == "<b>abc</b>"
    assert rendered_length(clip_html("🌿" * 10, 5)) == 4  # a pair of units is never cut in half


def test_split_prefers_paragraph_breaks_and_reopens_tags() -> None:
    paragraphs = ["word " * 300 for _ in range(4)]
    text = "<b>" + "\n\n".join(paragraphs) + "</b>"
    parts = split_html(text, 4096)
    assert len(parts) == 2
    for part in parts:
        assert rendered_length(part) <= 4096
        assert_valid_html(part)
        assert part.startswith("<b>") and part.endswith("</b>")  # reopened and closed
    assert parts[0].count("word") == 600  # two whole paragraphs in the first part


def test_split_falls_back_to_words_and_never_cuts_an_entity() -> None:
    text = "&amp;" * 5000  # one unbroken run of 5,000 characters
    parts = split_html(text, 4096)
    assert [rendered_length(p) for p in parts] == [4096, 904]
    assert all("&amp;" in p and not p.replace("&amp;", "").strip("&") for p in parts)


def test_split_drops_a_closing_tag_with_nothing_to_close() -> None:
    assert split_html("a</b>b") == ["ab"]


def test_a_short_text_is_one_part_and_an_empty_one_none() -> None:
    assert split_html("hello") == ["hello"]
    assert split_html("") == []


def test_a_note_is_cut_at_a_word_with_an_ellipsis() -> None:
    assert cut_note("short") == "short"
    cut = cut_note("word " * 1000)
    assert len(cut) <= 2000 and cut.endswith("word…")
