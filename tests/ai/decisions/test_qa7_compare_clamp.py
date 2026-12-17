"""QA7 photo_compare_inputs-1: `evidence` and `retake_hint` are cut to 600 characters and the cut is counted."""

from __future__ import annotations

from datetime import timedelta

from plantnurse.ai.schemas.decisions import COMPARE_TEXT_CHARS
from plantnurse.domain.enums import ComparisonOutcome, ViewType
from tests.ai.conftest import call_rows
from tests.ai.decisions.conftest import Rig
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import compare_output

LONG = "word " * 800


async def test_long_evidence_and_retake_hint_are_cut_and_counted(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier = await rig.photo(plant, ViewType.whole_plant)
    rig.clock.advance(timedelta(minutes=5))
    later = await rig.photo(plant, ViewType.whole_plant)
    scripted = compare_output(ComparisonOutcome.inconclusive).model_copy(
        update={"evidence": LONG, "retake_hint": LONG}
    )
    rig.fake.script("photo_compare", ok(scripted))
    result = await rig.comparer.compare(plant, later, earlier)
    assert len(result.evidence) <= COMPARE_TEXT_CHARS and result.evidence.endswith("…")
    assert result.retake_hint is not None and len(result.retake_hint) <= COMPARE_TEXT_CHARS
    (row,) = [r for r in await call_rows(rig.db) if r.route.value == "photo_compare"]
    assert sorted(row.clamped_fields) == ["evidence", "retake_hint"]
