"""The analyses cache table (acceptance 3, storage side): keys, insert-or-ignore and the discards."""

from __future__ import annotations

from sqlalchemy import select

from plantnurse.ai.analyses import Analyses, AnalysisKey
from plantnurse.container import Database
from plantnurse.db.models.ai import AnalysisRow
from plantnurse.domain.enums import Effort, Route
from plantnurse.domain.ids import PlantId
from tests.ai.conftest import seed_plants


def key(**changes: object) -> AnalysisKey:
    base: dict[str, object] = {
        "route": Route.identify,
        "model": "claude-sonnet-5-5",
        "effort": Effort.high,
        "prompt_shared": "shared_v1",
        "prompt_route": "identify_v1",
        "schema_hash": "s" * 64,
        "image_hashes": ("a", "b"),
        "caption": None,
    }
    return AnalysisKey(**{**base, **changes})  # type: ignore[arg-type]


def test_every_part_of_the_key_changes_the_digest() -> None:
    base = key().digest
    variants = [
        key(route=Route.diagnose),
        key(model="claude-opus-5-5"),
        key(effort=Effort.low),
        key(prompt_shared="shared_v2"),
        key(prompt_route="identify_v2"),
        key(schema_hash="t" * 64),
        key(image_hashes=("b", "a")),
        key(image_hashes=("a", "c")),
        key(image_hashes=("a",)),
        key(caption="x"),
        key(extra={"plant": 1}),
    ]
    assert len({v.digest for v in variants} | {base}) == len(variants) + 1
    assert key().digest == base  # deterministic
    assert key(caption="").digest != key(caption=None).digest


async def test_put_get_and_insert_or_ignore(analyses: Analyses) -> None:
    assert await analyses.get(key()) is None
    await analyses.put(key(), {"n": 1}, "claude-sonnet-5-5")
    await analyses.put(key(), {"n": 2}, "claude-sonnet-5-5")  # delivered twice: first stays
    stored = await analyses.get(key())
    assert stored is not None and stored.result == {"n": 1}
    assert stored.served_model == "claude-sonnet-5-5" and stored.plant_id is None
    assert stored.applied is False and stored.superseded is False


async def test_discard_with_images_and_for_plant(analyses: Analyses, db: Database) -> None:
    (plant,) = await seed_plants(db, ["Fern"], telegram_user_id=7001)
    await analyses.put(key(image_hashes=("a", "b")), {}, "m")
    await analyses.put(key(image_hashes=("c",)), {}, "m")
    await analyses.put(key(image_hashes=("a",), caption="p"), {}, "m", plant_id=plant)
    assert await analyses.discard_with_images(set()) == 0
    assert await analyses.discard_with_images({"a"}, unplanted=True) == 1  # the planted row stays
    assert await analyses.get(key(image_hashes=("a", "b"))) is None
    assert await analyses.get(key(image_hashes=("c",))) is not None
    assert await analyses.discard_with_images({"a"}) == 1  # now the planted one too
    assert await analyses.discard_with_images({"a"}) == 0  # idempotent
    await analyses.put(key(caption="q"), {}, "m", plant_id=plant)
    assert await analyses.discard_for_plant(plant) == 1
    assert await analyses.discard_for_plant(PlantId(plant + 1)) == 0
    async with db.session() as session:
        assert len((await session.execute(select(AnalysisRow.id))).all()) == 1
