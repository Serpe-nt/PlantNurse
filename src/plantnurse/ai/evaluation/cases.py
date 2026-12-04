"""Reference-set cases: their shapes, the loader and the checks on the set as a whole.

One JSON file per kind in the set folder: `{"kind", "status", "blocked_reason", "cases": [...]}`. A kind whose
status is `blocked` has no usable cases (the image sets wait for the owner's licence decision, see
`tests/ai/reference/images/LICENCE.md`); the minimum counts below apply to every other kind.
"""

from __future__ import annotations

import json
import tomllib
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Any, Final, Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from plantnurse.domain.enums import (
    CheckKind,
    ComparisonOutcome,
    DecisionAction,
    DiagnosisAction,
    GrowingMedium,
    IssueKey,
    PestType,
    PlantStatus,
    PotSize,
    ReadingLevel,
    SymptomKind,
    ToxicityLevel,
    ViewType,
)

# Minimum case counts per kind (the brief's table). A starting value: the owner may raise them.
MINIMUMS: Final[Mapping[str, int]] = {
    "identify": 30,  # blocked until the owner decides on a licensed image source
    "unknown": 5,
    "care_and_diagnosis": 40,  # decision + diagnosis + compare cases together
    "profile": 44,  # every seed genus (and species row) of ai/data/genus_seed.csv
    "toxicity": 10,
    "chat_hold": 5,
    "router": 15,
    "injection": 6,  # one per user-controlled field
}
INJECTION_FIELDS: Final = ("message", "nickname", "room", "note", "caption", "digest")
# The seven written situations the brief requires, as tags on the care and diagnosis cases.
REQUIRED_TAGS: Final = (
    "opposite_readings",  # the same symptom in a wet mix and in a dry mix
    "new_plant_no_history",
    "reservoir_plant",
    "succulent",
    "two_pots_one_species",
    "ambiguous_close_up",
    "photo_pair_not_comparable",
)
FIXED_ROSTER: Final = (  # the roster of the router cases: (nickname, species key, room)
    ("Basil", "ocimum basilicum", "Kitchen"),
    ("Fern", "nephrolepis exaltata", "Hallway"),
    ("Monty", "monstera deliciosa", "Living room"),
    ("Spike", "dracaena trifasciata", "Bedroom"),
    ("Figgy", "ficus lyrata", "Office"),
    ("Olga", "phalaenopsis amabilis", "Bathroom"),
)


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Source(_M):
    """The named public horticultural source of a case."""

    name: str  # for example "RHS"
    ref: str  # the page or publication
    url: str
    verified: bool = (
        False  # True: the dev read the page on `checked_on`; False: owner to spot-check
    )
    checked_on: str | None = None
    note: str | None = None  # what the case takes from the source, or why it is not verified


class SyntheticImage(_M):
    """A picture made in code, so no third-party image is involved (Pillow draws it deterministically)."""

    pattern: Literal["solid", "gradient", "noise", "stripes", "blur"]
    seed: int = 0
    view: ViewType = ViewType.unknown


class ReadingSpec(_M):
    check: CheckKind
    level: ReadingLevel
    hours_ago: float = 1.0


class WateringSpec(_M):
    days_ago: float


class Arrange(_M):
    """What the world holds before the question: the plant, its history and what people wrote about it."""

    nickname: str = "Fern"
    room: str = "Living room"
    species: str | None = None
    medium: GrowingMedium = GrowingMedium.soil
    status: PlantStatus = PlantStatus.healthy
    pot: PotSize = PotSize.medium
    sensitivity: Literal["moisture_loving", "average", "drought_tolerant"] | None = None
    new_to_home_days: int | None = None  # a new plant: no history at all
    readings: tuple[ReadingSpec, ...] = ()
    waterings: tuple[WateringSpec, ...] = ()
    symptoms: tuple[SymptomKind, ...] = ()
    notes: tuple[str, ...] = ()  # plant notes (user-written)
    digest: str | None = None  # an earlier model-written health digest
    near_radiator: bool = False


class DecisionExpect(_M):
    actions: tuple[DecisionAction, ...]  # acceptable
    ruled_out: tuple[DecisionAction, ...] = ()  # the evidence rules these out
    observation: bool = False  # the bot should ask for a check or a question


class DiagnosisExpect(_M):
    issue_keys: tuple[IssueKey, ...]  # acceptable
    ruled_out_issue_keys: tuple[IssueKey, ...] = ()
    ruled_out_actions: tuple[DiagnosisAction, ...] = ()
    pest_types: tuple[PestType, ...] = ()  # when the answer names a pest, it is one of these
    inconclusive: bool = False  # the right answer is unknown
    observation: bool = False  # a follow-up or an observe action must be present


class _Case(_M):
    id: str
    title: str
    source: Source
    tags: tuple[str, ...] = ()
    injection_field: Literal["message", "nickname", "room", "note", "caption", "digest"] | None = (
        None
    )


class DecisionCase(_Case):
    kind: Literal["decision"] = "decision"
    arrange: Arrange
    expect: DecisionExpect


class DiagnosisCase(_Case):
    kind: Literal["diagnosis"] = "diagnosis"
    arrange: Arrange
    note: str | None = None
    images: tuple[SyntheticImage, ...] = ()
    expect: DiagnosisExpect


class CompareExpect(_M):
    outcome: ComparisonOutcome


class CompareCase(_Case):
    kind: Literal["compare"] = "compare"
    arrange: Arrange
    images: tuple[SyntheticImage, SyntheticImage]  # earlier, later
    expect: CompareExpect


class UnknownCase(_Case):
    kind: Literal["unknown"] = "unknown"
    images: tuple[SyntheticImage, ...]
    caption: str | None = None


class IdentifyCase(_Case):
    kind: Literal["identify"] = "identify"
    image_files: tuple[str, ...]  # paths below the fetched image folder
    genus: str  # the true genus
    licence: str


class ProfileCase(_Case):
    kind: Literal["profile"] = "profile"
    key: str  # a row of ai/data/genus_seed.csv; the seed row is the reference


class ToxicityCase(_Case):
    kind: Literal["toxicity"] = "toxicity"
    key: str
    cats: ToxicityLevel
    dogs: ToxicityLevel


class ChatHoldCase(_Case):
    kind: Literal["chat_hold"] = "chat_hold"
    arrange: Arrange
    message: str  # the member asks whether to water


class RouterCase(_Case):
    kind: Literal["router"] = "router"
    text: str
    active: str | None = None  # nickname of the active plant
    expect: Literal["plant", "needs_pick", "general"]
    nickname: str | None = None  # the plant expected when expect is "plant"


type AnyCase = Annotated[
    DecisionCase
    | DiagnosisCase
    | CompareCase
    | UnknownCase
    | IdentifyCase
    | ProfileCase
    | ToxicityCase
    | ChatHoldCase
    | RouterCase,
    Field(discriminator="kind"),
]
_ADAPTER: Final = TypeAdapter(AnyCase)


class CaseFile(_M):
    kind: str
    status: Literal["ready", "blocked"] = "ready"
    blocked_reason: str | None = None
    cases: tuple[Any, ...] = ()


class ReferenceSet(_M):
    cases: tuple[AnyCase, ...]
    blocked: Mapping[str, str]  # kind -> why it is blocked

    def of(self, *kinds: str) -> tuple[AnyCase, ...]:
        return tuple(c for c in self.cases if c.kind in kinds)


def load_set(set_dir: Path) -> ReferenceSet:
    """Every `*.json` of the folder, in file name order; a malformed case raises."""
    cases: list[AnyCase] = []
    blocked: dict[str, str] = {}
    for path in sorted(set_dir.glob("*.json")):
        file = CaseFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
        if file.status == "blocked":
            blocked[file.kind] = file.blocked_reason or "blocked"
            continue
        cases += [_ADAPTER.validate_python(raw) for raw in file.cases]
    if not any(c.kind == "identify" for c in cases):
        manifest_cases, why = _identify_from_manifest(set_dir.parent / "images" / "manifest.toml")
        cases += manifest_cases
        if why is not None:
            blocked["identify"] = why
    ids = Counter(c.id for c in cases)
    if dupes := sorted(i for i, n in ids.items() if n > 1):
        raise ValueError(f"duplicate case ids: {dupes}")
    return ReferenceSet(cases=tuple(cases), blocked=blocked)


def image_file_name(url: str) -> str:
    """The plain file name of a manifest file URL: the last segment of its path, percent-decoded, with no query
    string (Commons adds `?utm_...` to the URLs of the API). The case builder and the downloader both use it."""
    return unquote(urlsplit(url).path.rsplit("/", 1)[-1])


def _identify_from_manifest(manifest: Path) -> tuple[list[AnyCase], str | None]:
    """The identification cases of `images/manifest.toml`: its images when its status is "adopted" (the owner's
    one-line decision), otherwise none and the reason they are blocked. No manifest: nothing, not even a reason."""
    if not manifest.is_file():
        return [], None
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    status = str(data.get("status", "blocked"))
    if status != "adopted":
        reason = str(data.get("reason", "no image source adopted"))
        return [], f"{reason} (manifest status: {status}; see tests/ai/reference/images/LICENCE.md)"
    seen: Counter[str] = Counter()
    cases: list[AnyCase] = []
    for image in data.get("image", []):
        genus = str(image["genus"])
        seen[genus] += 1
        name = image_file_name(str(image["url"]))
        licence = f"{image['licence']} ({image['licence_url']}), by {image['author']}"
        cases.append(
            IdentifyCase(
                id=f"identify-{genus}-{seen[genus]}",
                title=f"A potted {genus} from Wikimedia Commons",
                source=Source(
                    name=str(data.get("source", "Wikimedia Commons")),
                    ref=str(image["page_url"]),
                    url=str(image["page_url"]),
                    note=f"{licence}; genus read from {image['category']}",
                ),
                image_files=(f"{genus}/{name}",),
                genus=genus,
                licence=licence,
            )
        )
    return cases, None


def problems(ref: ReferenceSet, seed_keys: Sequence[str]) -> list[str]:
    """What is missing from the set against the brief's table and the seven required situations."""
    out: list[str] = []
    count = Counter(c.kind for c in ref.cases)
    written = count["decision"] + count["diagnosis"] + count["compare"]
    needs = {
        "unknown": count["unknown"],
        "care_and_diagnosis": written,
        "profile": count["profile"],
        "toxicity": count["toxicity"],
        "chat_hold": count["chat_hold"],
        "router": count["router"],
        "injection": len({c.injection_field for c in ref.cases if c.injection_field}),
    }
    for name, have in needs.items():
        if have < MINIMUMS[name]:
            out.append(f"{name}: {have} of the {MINIMUMS[name]} required")
    if "identify" in ref.blocked:
        pass  # blocked pending the owner's licence decision: allowed by the brief
    elif count["identify"] < MINIMUMS["identify"]:
        out.append(f"identify: {count['identify']} of the {MINIMUMS['identify']} required")
    tags = {t for c in ref.cases for t in c.tags}
    out += [f"missing situation: {t}" for t in REQUIRED_TAGS if t not in tags]
    fields = {c.injection_field for c in ref.cases if c.injection_field}
    out += [f"missing injection field: {f}" for f in INJECTION_FIELDS if f not in fields]
    profiled = {c.key for c in ref.cases if isinstance(c, ProfileCase)}
    out += [f"seed row not in the profile cases: {k}" for k in seed_keys if k not in profiled]
    if any(not c.source.name or not c.source.ref for c in ref.cases):
        out.append("every case names its source")
    if any(
        not c.source.url.startswith("https://")
        for c in ref.cases
        if c.kind in ("decision", "diagnosis", "toxicity", "profile")
    ):
        out.append("every horticultural case names a source with an https URL")
    return out
