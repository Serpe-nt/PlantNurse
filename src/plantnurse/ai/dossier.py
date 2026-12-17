"""The plant dossier B (ai-routes.md 6): deterministic text, stored in `dossiers`, rebuilt only when its inputs change.

Fixed order: identity, species digest (classes, never numbers), room and light verdict band, pot and medium,
health history digest, care pattern (typical interval, never "days since"), standing instructions, the
newest notes. Every person-written or model-written value is fenced with its cap. No date relative to
today, no weather, no clock time: the only date is the allow-listed `new to the home since <Month YYYY>`.
`standing_instructions` and `health_digest` live in the same row and survive a rebuild; they change only
when a rescue plan or a weekly review is applied.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import logging
import re
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Final

from sqlalchemy import delete, select
from sqlalchemy.dialects.sqlite import insert

from plantnurse.ai import dateguard
from plantnurse.ai.fence import fence, truncation_mark, truncation_rewind
from plantnurse.ai.guard_context import Ports, profile_of
from plantnurse.ai.routes import DOSSIER_MAX_CHARS, FENCE_CAPS
from plantnurse.clock import Clock
from plantnurse.db.models.ai import DossierRow
from plantnurse.domain.ai import Dossier
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import CheckKind, GrowingMedium, WateringSensitivity
from plantnurse.domain.errors import NotAvailable, NotFound
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Plant
from plantnurse.events import TxSource

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
DOSSIER_NOTES: Final = 3  # starting value (ai-routes.md 6): newest notes in B
DOSSIER_NOTE_CAP: Final = FENCE_CAPS["dossier_note"]  # starting value 500 characters each
DIGEST_CAP: Final = FENCE_CAPS[
    "digest"
]  # starting value 600: standing instructions and health digest
CYCLES_FOR_PATTERN: Final = 6  # starting value: past cycles read for the typical interval
FORMAT_VERSION: Final = (
    "dossier_v1"  # part of the inputs hash: a layout change rebuilds every dossier
)
# -------------------------------------------------------------------------------------------------

_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
# Pot and plant sizes in cm: (key in the pot inputs, label in the text), in text order.
_SIZE_LABELS: Final = (
    ("diameter_cm", "pot diameter"),
    ("height_cm", "pot height"),
    ("plant_height_cm", "plant height"),
)
_ALLOWED = re.compile(r"new to the home since [A-Z][a-z]+ \d{4}")


def allow_list(text: str) -> tuple[str, ...]:
    """The stable-fact phrases the date guard lets through in `text`."""
    return tuple(sorted(set(_ALLOWED.findall(text))))


def check_kind_for(
    medium: GrowingMedium, sensitivity: WateringSensitivity | None
) -> CheckKind | None:
    """care-rules.md section 1: the check kind of a growing medium (None: water culture)."""
    if medium is GrowingMedium.water_culture:
        return None
    if medium is GrowingMedium.bark:
        return CheckKind.bark_weight
    if medium is GrowingMedium.clay_pebbles_reservoir:
        return CheckKind.reservoir
    if sensitivity is WateringSensitivity.moisture_loving:
        return CheckKind.top_2cm
    if sensitivity is WateringSensitivity.drought_tolerant:
        return CheckKind.whole_pot
    return CheckKind.finger_depth


def median_interval_days(starts: list[datetime]) -> int | None:
    """Median of the gaps in days between consecutive cycle starts, rounded half up; None under 2 cycles
    or when it rounds to under 1 day (duplicate or corrected entries: a 0-day interval is not a fact)."""
    ordered = sorted(starts)
    gaps = sorted((b - a).total_seconds() / 86_400 for a, b in itertools.pairwise(ordered))
    if not gaps:
        return None
    mid = len(gaps) // 2
    median = gaps[mid] if len(gaps) % 2 else (gaps[mid - 1] + gaps[mid]) / 2
    return days if (days := int(median + 0.5)) >= 1 else None


def _yes(value: bool | None) -> str:
    return "unknown" if value is None else ("yes" if value else "no")


def render(inputs: dict[str, Any], *, notes: int, digest_cap: int, standing_cap: int) -> str:
    """The dossier text of `inputs`; `notes`, `digest_cap` and `standing_cap` are the shrink knobs."""
    i = inputs
    nick = fence("nickname", "user", i["nickname"], FENCE_CAPS["nickname"])
    if i["species_name"]:
        name = fence("species_name", "user", i["species_name"], FENCE_CAPS["species_name"])
    else:
        name = "not known"
    if i["species_key"] is None:
        who = f"Species: {name}. The species is not identified; confidence: none."
    else:
        state = "confirmed" if i["species_confirmed"] else "not confirmed"
        conf = "unknown" if i["species_confidence"] is None else f"{i['species_confidence']:.2f}"
        who = (
            f"Species: {name} (key {i['species_key']}), {state}, identification confidence {conf}."
        )
    lines = [f"Plant: {nick}", who]
    if i["new_to_home_since"]:
        lines.append(f"The plant is {i['new_to_home_since']}.")
    p = i["profile"]
    review = "unreviewed profile" if not p["reviewed"] else "reviewed profile"
    lines.append(
        f"Species digest ({review}, {p['level']} level): light class {p['light_class']}; "
        f"sun tolerance {p['sun_tolerance']}; watering sensitivity {p['watering_sensitivity']}; "
        f"humidity need {p['humidity_need']}; frost tender {_yes(p['frost_tender'])}; "
        f"crown rot prone {_yes(p['crown_rot_prone'])}."
    )
    room = fence("room", "user", i["room"], FENCE_CAPS["room_name"]) if i["room"] else "not placed"
    verdict = i["light"]
    light = (
        "light verdict not available"
        if verdict is None
        else f"light verdict band {verdict['band']}; scorch risk {_yes(verdict['scorch_risk'])}"
    )
    lines.append(f"Room: {room}; {light}.")
    pot = i["pot"]
    sizes = "".join(  # owner decision 2026-12-12: only the sizes that are set, in this order
        f"; {label} {pot[key]:g} cm" for key, label in _SIZE_LABELS if pot.get(key) is not None
    )
    lines.append(
        f"Pot and medium: medium {pot['medium']}; pot size {pot['size']}{sizes}; material {pot['material']}; "
        f"drainage {pot['drainage']}; saucer {_yes(pot['saucer'])}; near a radiator {_yes(pot['radiator'])}; "
        f"outdoors {_yes(pot['outdoor'])}."
    )
    issues = ", ".join(i["open_issues"]) or "none"
    health = f"Health: status {i['status']}; open diagnosis issues: {issues}."
    if i["health_digest"] and digest_cap > 1:
        health += (
            f" Review digest: {fence('health_digest', 'model', i['health_digest'], digest_cap)}"
        )
    lines.append(health)
    if i["interval_days"] is None:
        pattern = "Care pattern: not enough watering history yet"
    else:
        pattern = f"Care pattern: typical watering interval {i['interval_days']} days"
    check = i["check_kind"]
    lines.append(f"{pattern}; check method {check if check else 'none (water culture)'}.")
    if i["standing_instructions"] and standing_cap > 1:
        stand = fence("standing_instructions", "model", i["standing_instructions"], standing_cap)
        lines.append(f"Standing instructions: {stand}")
    shown = i["notes"][:notes]
    if shown:
        lines.append("Newest notes, newest first:")
        lines.extend(f"- {fence('note', 'user', n, DOSSIER_NOTE_CAP)}" for n in shown)
    return "\n".join(lines)


def fit(inputs: dict[str, Any], max_chars: int = DOSSIER_MAX_CHARS) -> str:
    """The text within `max_chars`: oldest notes go first, then the health digest is cut from its end,
    then the standing instructions."""
    notes = len(inputs["notes"][:DOSSIER_NOTES])
    digest, standing = DIGEST_CAP, DIGEST_CAP
    while True:
        mark = truncation_mark()
        text = render(inputs, notes=notes, digest_cap=digest, standing_cap=standing)
        if len(text) <= max_chars:
            return text
        truncation_rewind(mark)  # a trial pass that is thrown away is not counted
        if notes > 0:
            notes -= 1
        elif digest > 1:
            digest = max(1, digest - 50)
        elif standing > 1:
            standing = max(1, standing - 50)
        else:
            return text[:max_chars]  # unreachable in practice: the fixed lines are far shorter


@dataclass(frozen=True)
class StoredDossier:
    plant_id: PlantId
    text: str
    text_hash: str
    inputs_hash: str
    standing_instructions: str | None
    health_digest: str | None
    built_at: datetime
    # inputs hash without the open diagnosis issue keys: recording a diagnosis must not change the
    # facts a repeat of the same diagnose request is cached on (set by `Dossiers.ensure`, not stored)
    facts_hash: str = ""

    def dto(self) -> Dossier:
        return Dossier(
            plant_id=self.plant_id,
            text=self.text,
            text_hash=self.text_hash,
            inputs_hash=self.inputs_hash,
            built_at=self.built_at,
        )


class Dossiers:
    """Builds, stores and serves dossiers. `ensure` is the only way a dossier is written."""

    def __init__(self, *, db: TxSource, clock: Clock, ports: Ports) -> None:
        self._db = db
        self._clock = clock
        self._ports = ports
        self._locks: dict[int, asyncio.Lock] = {}

    async def get(self, plant_id: PlantId) -> StoredDossier | None:
        async with self._db.session() as session:
            row = (
                await session.execute(select(DossierRow).where(DossierRow.plant_id == plant_id))
            ).scalar_one_or_none()
            if row is None:
                return None
            return StoredDossier(
                PlantId(row.plant_id),
                row.text,
                row.text_hash,
                row.inputs_hash,
                row.standing_instructions,
                row.health_digest,
                row.built_at,
            )

    async def gather(
        self, plant: Plant, standing: str | None, digest: str | None
    ) -> dict[str, Any]:
        """Every input of the text, as data. No clock, no weather, no "days since"."""
        ports = self._ports
        profile = await profile_of(ports, plant)
        room = None
        if plant.placement is not None:
            try:
                room = (await ports.inventory.room(plant.placement.room_id)).name
            except NotFound:
                room = None
        verdict = None
        light = ports.light
        if light is not None:
            try:
                v = await light.light_verdict(plant.id, profile.light_class, profile.sun_tolerance)
                verdict = {"band": v.band.value, "scorch_risk": v.scorch_risk}
            except (NotAvailable, NotFound):
                verdict = None
        diagnoses = await ports.health.diagnoses(plant.id)
        open_issues = sorted(
            {
                d.content.issue_key.value
                for d in diagnoses
                if d.superseded_by is None and d.closed_at is None
            }
        )
        cycles = await ports.care.cycles(plant.id, limit=CYCLES_FOR_PATTERN)
        interval = median_interval_days([c.watering.happened_at for c in cycles])
        check = check_kind_for(plant.medium, profile.watering_sensitivity)
        notes = sorted(
            await ports.notes.list(plant.id), key=lambda n: (n.created_at, n.id), reverse=True
        )
        since = None
        if plant.new_to_home_on is not None:
            since = (
                f"new to the home since {_MONTHS[plant.new_to_home_on.month - 1]} "
                f"{plant.new_to_home_on.year}"
            )
        # sizes enter the inputs only when set, so a plant without them keeps its stored inputs hash
        sizes = {
            key: value
            for key, value in (
                ("diameter_cm", plant.pot_diameter_cm),
                ("height_cm", plant.pot_height_cm),
                ("plant_height_cm", plant.plant_height_cm),
            )
            if value is not None
        }
        return {
            "format": FORMAT_VERSION,
            "nickname": plant.nickname,
            "species_key": plant.species_key,
            "species_name": plant.species_name,
            "species_confidence": None
            if plant.species_confidence is None
            else round(plant.species_confidence, 2),
            "species_confirmed": plant.species_confirmed,
            "new_to_home_since": since,
            "profile": {
                "level": profile.level.value,
                "reviewed": profile.reviewed,
                "light_class": profile.light_class.value,
                "sun_tolerance": profile.sun_tolerance.value,
                "watering_sensitivity": profile.watering_sensitivity.value,
                "humidity_need": profile.humidity_need.value,
                "frost_tender": profile.frost_tender,
                "crown_rot_prone": profile.crown_rot_prone,
            },
            "room": room,
            "light": verdict,
            "pot": {
                "medium": plant.medium.value,
                "size": plant.pot_size.value,
                "material": plant.pot_material.value,
                "drainage": plant.drainage.value,
                "saucer": plant.saucer,
                "radiator": plant.near_radiator,
                "outdoor": plant.outdoor,
                **sizes,
            },
            "status": plant.status.value,
            "open_issues": open_issues,
            "health_digest": digest,
            "interval_days": interval,
            "check_kind": None if check is None else check.value,
            "standing_instructions": standing,
            "notes": [n.text for n in notes[:DOSSIER_NOTES]],
        }

    async def ensure(self, plant_id: PlantId) -> StoredDossier:
        """The current dossier; rebuilt (and stored) exactly when its inputs hash differs from the stored one.
        NotFound for an unknown plant."""
        lock = self._locks.setdefault(int(plant_id), asyncio.Lock())
        async with lock:
            plant = await self._ports.inventory.plant(plant_id)
            stored = await self.get(plant_id)
            standing = None if stored is None else stored.standing_instructions
            digest = None if stored is None else stored.health_digest
            inputs = await self.gather(plant, standing, digest)
            inputs_hash = content_hash(inputs)
            facts_hash = content_hash({k: v for k, v in inputs.items() if k != "open_issues"})
            if stored is not None and stored.inputs_hash == inputs_hash:
                return replace(stored, facts_hash=facts_hash)
            text = fit(inputs)
            dateguard.check("B", text, allow_list(text))
            text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            now = self._clock.now()
            values = {
                "text": text,
                "text_hash": text_hash,
                "inputs_hash": inputs_hash,
                "built_at": now,
            }
            statement = insert(DossierRow).values(plant_id=plant_id, **values)
            statement = statement.on_conflict_do_update(index_elements=["plant_id"], set_=values)
            async with self._db.transaction() as session:
                await session.execute(statement)
            return StoredDossier(
                plant_id, text, text_hash, inputs_hash, standing, digest, now, facts_hash
            )

    async def set_fields(
        self, plant_id: PlantId, *, standing: str | None = None, digest: str | None = None
    ) -> StoredDossier:
        """Replace `standing_instructions` and/or `health_digest` (a rescue plan or a review was applied),
        then rebuild. A value left as None keeps what is stored."""
        await self.ensure(plant_id)  # the row must exist
        values: dict[str, Any] = {}
        if standing is not None:
            values["standing_instructions"] = standing
        if digest is not None:
            values["health_digest"] = digest
        if values:
            async with self._db.transaction() as session:
                row = (
                    await session.execute(select(DossierRow).where(DossierRow.plant_id == plant_id))
                ).scalar_one()
                for name, value in values.items():
                    setattr(row, name, value)
        return await self.ensure(plant_id)

    async def delete(self, plant_id: PlantId) -> None:
        async with self._db.transaction() as session:
            await session.execute(delete(DossierRow).where(DossierRow.plant_id == plant_id))
