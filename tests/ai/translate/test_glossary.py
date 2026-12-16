"""The translate prompt carries the whole glossary of i18n.md section 7, in the Ukrainian spelling of the contract."""

from __future__ import annotations

from pathlib import Path

from plantnurse.ai.layout import latest_prompt

CONTRACT = Path(__file__).resolve().parents[3] / "docs" / "contracts" / "i18n.md"


def glossary_rows() -> list[tuple[str, str]]:
    """(English, Ukrainian) cells of the section 7 table, read from the contract file."""
    text = CONTRACT.read_text(encoding="utf-8")
    section = text.split("## 7. Glossary", 1)[1].split("\n## ", 1)[0]
    rows = []
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 2 and cells[0] != "English" and not set(cells[0]) <= {"-"}:
            rows.append((cells[0], cells[1]))
    return rows


def test_the_glossary_table_was_found() -> None:
    assert len(glossary_rows()) >= 30


def test_every_glossary_row_is_in_the_prompt() -> None:
    prompt = latest_prompt("translate").text
    missing = [(en, uk) for en, uk in glossary_rows() if uk not in prompt or en not in prompt]
    assert missing == []


def test_the_prompt_uses_the_contract_apostrophe() -> None:
    prompt = latest_prompt("translate").text
    assert "ʼ" in prompt and chr(0x2019) not in prompt  # U+02BC in, U+2019 out
