#!/usr/bin/env python3
"""Turn one household plant with photos into an identification case of the reference set.

    uv run python scripts/export_eval_cases.py --plant-id 7 --genus monstera [--owner-verified]

Household plants join the set only through this script, and only when the owner has identified the plant
independently of the bot's own suggestion: the plant's species must be confirmed by a member, and a species
that came with an identification confidence (the bot suggested it) is refused unless --owner-verified says the
owner checked it some other way. Photos are copied (the stored 1568 px copy) to a git-ignored folder; nothing is
committed. The case file loads with plantnurse.ai.evaluation.cases.load_set.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from plantnurse.ai.evaluation.cases import CaseFile, IdentifyCase, Source
from plantnurse.domain.enums import PhotoSize
from plantnurse.domain.errors import NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Inventory, Photos

OUT = Path("data/reference_cases")  # git-ignored
MAX_PHOTOS = 5


class ExportRefused(Exception):
    """The plant may not enter the reference set; the message says why."""


async def export_plant(
    inventory: Inventory,
    photos: Photos,
    plant_id: PlantId,
    *,
    genus: str,
    owner_verified: bool,
    out: Path,
) -> Path:
    genus = genus.strip().lower()
    if not genus or " " in genus:
        raise ExportRefused("--genus is the true genus, one lower-case word")
    try:
        plant = await inventory.plant(plant_id)
    except NotFound as exc:
        raise ExportRefused(f"plant {plant_id} does not exist") from exc
    if not plant.species_confirmed:
        raise ExportRefused("the plant's species is not confirmed by a member")
    if plant.species_confidence is not None and not owner_verified:
        raise ExportRefused(
            "the species came from the bot's own suggestion (it has an identification confidence); "
            "pass --owner-verified only when the owner identified it independently"
        )
    if plant.species_key is not None and str(plant.species_key).split(" ")[0] != genus:
        raise ExportRefused(f"the confirmed species is {plant.species_key}, not genus {genus}")
    attachments = await photos.attachments(plant.id, limit=MAX_PHOTOS)
    if not attachments:
        raise ExportRefused("the plant has no photos")
    folder = out / "images"
    folder.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    for n, attachment in enumerate(sorted(attachments, key=lambda a: a.id), start=1):
        stored = await photos.stored(attachment.id, PhotoSize.px1568)
        name = (
            f"household-{int(plant.id)}-{n}.{'png' if stored.media_type == 'image/png' else 'jpg'}"
        )
        (folder / name).write_bytes(stored.data)
        names.append(f"household/{name}")
    case = IdentifyCase(
        id=f"identify-household-{int(plant.id)}",
        title=f"A household plant of genus {genus}",
        source=Source(
            name="Household",
            ref=f"plant {int(plant.id)}, photographed by the household and identified by its owner",
            url="",
            verified=False,
            note="Owner's own photographs; private use; never committed.",
        ),
        image_files=tuple(names),
        genus=genus,
        licence="owner's own photographs, private use",
    )
    path = out / f"identify-household-{int(plant.id)}.json"
    body = CaseFile(kind="identify", status="ready", cases=(case.model_dump(mode="json"),))
    path.write_text(
        json.dumps(body.model_dump(mode="json"), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plant-id", type=int, required=True)
    parser.add_argument("--genus", required=True)
    parser.add_argument("--owner-verified", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    from plantnurse.app import build_app
    from plantnurse.clock import SystemClock
    from plantnurse.config import Settings

    app = build_app(Settings(_env_file=None), SystemClock(), None, None)
    inventory, photos = app.container.get(Inventory), app.container.get(Photos)

    async def go() -> Path:
        try:
            return await export_plant(
                inventory, photos, PlantId(args.plant_id),
                genus=args.genus, owner_verified=args.owner_verified, out=args.out,
            )  # fmt: skip
        finally:
            await app.container.db.close()

    try:
        path = asyncio.run(go())
    except ExportRefused as exc:
        print(f"refusing to export: {exc}", file=sys.stderr)
        return 2
    print(f"case written to {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
