"""Acceptance 6: photo_compare on the wire and in Health. Inconclusive records nothing; a recorded comparison is
recorded once; the bytes sent are the stored 1568 px copies; the earlier photo is picked as the contract says."""

from __future__ import annotations

import base64
from datetime import timedelta
from typing import Any

import pytest

from plantnurse.domain.ai import CompareOutput
from plantnurse.domain.enums import ComparisonOutcome, PhotoSize, PlantStatus, ViewType
from plantnurse.domain.errors import NotFound, ValidationFailed
from tests.ai.conftest import call_rows
from tests.ai.decisions.conftest import Rig
from tests.fakes.claude_client import fallback, invalid, max_tokens, ok, refusal
from tests.fakes.factories_edges import compare_output


async def pair(
    rig: Rig,
    plant: Any,
    earlier: ViewType = ViewType.whole_plant,
    later: ViewType = ViewType.whole_plant,
) -> tuple[Any, Any]:
    first = await rig.photo(plant, earlier)
    rig.clock.advance(timedelta(minutes=5))
    second = await rig.photo(plant, later)
    return first, second


async def test_the_two_stored_1568_copies_go_out_byte_for_byte_earlier_then_later(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant)
    rig.fake.script("photo_compare", ok(compare_output(ComparisonOutcome.better)))
    await rig.comparer.compare(plant, later, earlier)
    request = rig.fake.requests[-1]
    body = request.body
    assert request.route == "photo_compare" and body["output_config"]["effort"] == "medium"
    first = body["messages"][0]["content"]
    assert [b["type"] for b in first] == [
        "text",
        "image",
        "image",
        "text",
    ]  # B, earlier, later, the input
    sent = [base64.b64decode(b["source"]["data"]) for b in first if b["type"] == "image"]
    stored = [await rig.services.photos.stored(a, PhotoSize.px1568) for a in (earlier, later)]
    assert sent == [s.data for s in stored]
    assert (
        "Earlier photo: attached" in first[-1]["text"]
        and "Later photo: attached" in first[-1]["text"]
    )
    assert [m["role"] for m in body["messages"]] == ["user"]  # no G on this route
    assert body["system"][1]["cache_control"] == {"type": "ephemeral"}


async def test_a_whole_plant_against_a_leaf_close_up_is_inconclusive_and_records_nothing(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant, ViewType.whole_plant, ViewType.close_up)
    scripted = CompareOutput(
        outcome=ComparisonOutcome.inconclusive,
        evidence="One photo shows the whole plant, the other a single leaf.",
        inconclusive_reason="views_differ",
        retake_hint="Take the whole plant from the same spot.",
        earlier_view=ViewType.whole_plant,
        later_view=ViewType.close_up,
    )
    rig.fake.script("photo_compare", ok(scripted))
    result = await rig.comparer.compare(plant, later, earlier)
    assert result.outcome is ComparisonOutcome.inconclusive
    assert (result.inconclusive_reason, result.retake_hint) == (
        "views_differ",
        "Take the whole plant from the same spot.",
    )
    assert result.comparison_id is None and result.superseded is False
    assert await rig.services.health.photo_comparisons(plant) == ()
    assert (await rig.services.health.plans(plant)) == ()  # no status suggestion either
    assert (await rig.services.inventory.plant(plant)).status is PlantStatus.stressed


async def test_an_inconclusive_answer_without_a_reason_gets_other(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant)
    scripted = compare_output(ComparisonOutcome.inconclusive).model_copy(
        update={"inconclusive_reason": None}
    )
    rig.fake.script("photo_compare", ok(scripted))
    result = await rig.comparer.compare(plant, later, earlier)
    assert result.inconclusive_reason == "other"
    (row,) = [r for r in await call_rows(rig.db) if r.route.value == "photo_compare"]
    assert list(row.clamped_fields) == ["inconclusive_reason"]


async def test_better_is_recorded_once_with_its_evidence_and_the_analysis(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant)
    rig.fake.script("photo_compare", ok(compare_output(ComparisonOutcome.better)), repeat=True)
    result = await rig.comparer.compare(plant, later, earlier)
    again = await rig.comparer.compare(plant, later, earlier)
    (record,) = await rig.services.health.photo_comparisons(plant)
    assert result.comparison_id == record.id == again.comparison_id
    assert (record.earlier_attachment_id, record.later_attachment_id) == (earlier, later)
    assert (record.outcome, record.evidence) == (ComparisonOutcome.better, "Visible evidence.")
    assert (again.from_cache, rig.calls("photo_compare")) == (True, 1)
    assert await rig.analysis_count() == 1


async def test_the_model_view_type_is_stored_only_where_it_was_unknown(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant, ViewType.unknown, ViewType.whole_plant)
    rig.fake.script(
        "photo_compare",
        ok(
            compare_output(
                ComparisonOutcome.same, earlier_view=ViewType.detail, later_view=ViewType.detail
            )
        ),
    )
    await rig.comparer.compare(plant, later, earlier)
    photos = rig.services.photos
    assert (await photos.attachment(earlier)).view_type is ViewType.detail
    assert (await photos.attachment(later)).view_type is ViewType.whole_plant  # a known one stays


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (refusal("bio"), "refused"),
        (max_tokens("{"), "truncated"),
        (invalid("nope"), "invalid_output"),
    ],
)
async def test_a_failed_call_is_inconclusive_and_never_cached(
    rig: Rig, answer: Any, reason: str
) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant)
    rig.fake.script("photo_compare", answer)
    result = await rig.comparer.compare(plant, later, earlier)
    assert (result.outcome, result.inconclusive_reason, result.retake_hint) == (
        ComparisonOutcome.inconclusive,
        reason,
        None,
    )
    assert (
        await rig.analysis_count() == 0 and await rig.services.health.photo_comparisons(plant) == ()
    )


async def test_a_fallback_served_answer_is_used_and_recorded_but_not_cached(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant)
    rig.fake.script(
        "photo_compare", fallback("claude-sonnet-5", ok(compare_output(ComparisonOutcome.worse)))
    )
    result = await rig.comparer.compare(plant, later, earlier)
    assert result.outcome is ComparisonOutcome.worse and result.comparison_id is not None
    assert await rig.analysis_count() == 0


async def test_a_plant_that_changed_meanwhile_gets_the_answer_as_superseded_history_only(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    earlier, later = await pair(rig, plant)
    gate = rig.fake.hold("photo_compare")
    rig.fake.script("photo_compare", ok(compare_output(ComparisonOutcome.better)))
    import asyncio

    task = asyncio.create_task(rig.comparer.compare(plant, later, earlier))
    await asyncio.sleep(0)
    for _ in range(50):
        if rig.fake.requests:
            break
        await asyncio.sleep(0.01)
    await rig.set_status(plant, PlantStatus.critical)  # the revision moves while the request is out
    gate.release()
    result = await task
    assert result.outcome is ComparisonOutcome.better
    assert result.superseded is True and result.comparison_id is None
    assert await rig.services.health.photo_comparisons(plant) == ()


async def test_without_an_earlier_photo_there_is_no_call(rig: Rig) -> None:
    plant = await rig.plant("Fern")
    only = await rig.photo(plant)
    result = await rig.comparer.compare(plant, only)
    assert (result.inconclusive_reason, result.earlier_attachment_id) == ("no_earlier_photo", None)
    assert rig.calls("photo_compare") == 0


async def test_the_automatic_earlier_photo_falls_back_to_any_view_when_none_matches(
    rig: Rig,
) -> None:
    plant = await rig.plant("Fern")
    old = await rig.photo(plant, ViewType.close_up)
    rig.clock.advance(timedelta(minutes=5))
    newer = await rig.photo(plant, ViewType.detail)
    rig.clock.advance(timedelta(minutes=5))
    later = await rig.photo(
        plant, ViewType.whole_plant
    )  # no earlier whole_plant: the latest of any view
    unknown = await rig.photo(plant, ViewType.unknown)
    rig.fake.script("photo_compare", ok(compare_output(ComparisonOutcome.same)), repeat=True)
    assert (await rig.comparer.compare(plant, later)).earlier_attachment_id == newer
    rig.clock.advance(timedelta(minutes=5))
    last = await rig.photo(
        plant, ViewType.unknown
    )  # unknown later view: the latest earlier of any view
    assert (await rig.comparer.compare(plant, last)).earlier_attachment_id == unknown
    assert old != newer


async def test_the_pair_must_belong_to_the_plant_and_be_in_order(rig: Rig) -> None:
    plant, other = await rig.plant("Fern"), await rig.plant("Basil")
    earlier, later = await pair(rig, plant)
    foreign = await rig.photo(other)
    with pytest.raises(ValidationFailed) as foreign_error:
        await rig.comparer.compare(plant, foreign, earlier)
    assert "other_plant" in str(foreign_error.value)
    with pytest.raises(ValidationFailed) as order_error:
        await rig.comparer.compare(plant, earlier, later)
    assert "not_earlier" in str(order_error.value)
    with pytest.raises(NotFound):
        await rig.comparer.compare(plant, type(later)(99_999), earlier)
    assert rig.calls("photo_compare") == 0
