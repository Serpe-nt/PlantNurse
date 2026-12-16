"""Art: the approved image library (docs/contracts/art.md).

Protocol, DTOs, the key grammar and the constants. Implementation: plantnurse.art (T43).

Generated art never carries text, numbers or data, and nothing is used until the admin approves it.
The output check of an implementation cannot see stray lettering, watermarks or unsuitable content;
that is why every asset waits for approval.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, ConfigDict

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import ArtKind, ArtState, Language
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import ArtAssetId, AssetKey, MemberId

# (area, name) of every interface illustration, in generation order. Fixed by the contract.
UI_ASSETS: tuple[tuple[str, str], ...] = (
    ("onboarding", "welcome"),
    ("onboarding", "city"),
    ("onboarding", "room"),
    ("onboarding", "first_plant"),
    ("onboarding", "members"),
    ("tour", "about"),
    ("tour", "messages"),
    ("tour", "switches"),
    ("empty", "plants"),
    ("empty", "rooms"),
    ("empty", "today"),
    ("empty", "triage"),
    ("empty", "photos"),
    ("empty", "report"),
)
BACKDROP_COUNT: int = 3  # starting value
AVATAR_CANDIDATES: int = 3  # starting value
SPLASH_CANDIDATES: int = 2  # starting value
# (width, height) per kind; the aspect ratio is binding, the pixel size a starting value.
ART_SIZES: Mapping[ArtKind, tuple[int, int]] = MappingProxyType(
    {
        ArtKind.species_illustration: (1024, 1024),
        ArtKind.interface_illustration: (1024, 1024),
        ArtKind.card_backdrop: (1024, 1280),
        ArtKind.avatar: (1024, 1024),
        ArtKind.splash: (1080, 1920),
    }
)
ART_IMAGE_COST_USD: Decimal = Decimal("0.01")  # Meta Muse Image price per image (PLAN section 17)
APPROVAL_NOTE: str = "Check for stray letters, numbers or watermarks before approving"
DISCLOSURE: str = (
    "Species names and scenery descriptions are sent to Meta to generate decorative images."
)
# The two texts above in each language (i18n.md); English is the constant itself.
APPROVAL_NOTE_TEXT: Mapping[Language, str] = MappingProxyType(
    {
        Language.en: APPROVAL_NOTE,
        Language.uk: "Перед схваленням перевірте, чи немає випадкових літер, цифр або водяних знаків",
    }
)
DISCLOSURE_TEXT: Mapping[Language, str] = MappingProxyType(
    {
        Language.en: DISCLOSURE,
        Language.uk: "Назви видів і описи краєвидів надсилаються до Meta для створення декоративних зображень.",
    }
)

_UI_KEYS = frozenset(f"{area}.{name}" for area, name in UI_ASSETS)
_NUMBER = re.compile(r"[1-9][0-9]*")


def _species_key_ok(text: str) -> bool:
    """SpeciesKey (domain.md section 1): lower case ASCII, single spaces, 1-64 characters, normalised."""
    return (
        1 <= len(text) <= 64
        and text.isascii()
        and text.isprintable()
        and text == " ".join(text.lower().split())
    )


def _numbered(text: str, limit: int) -> bool:
    return _NUMBER.fullmatch(text) is not None and 1 <= int(text) <= limit


def asset_kind(key: str) -> ArtKind:
    """Kind of an asset key by the grammar of art.md; ValidationFailed("key", ...) when it breaks it."""
    prefix, sep, rest = key.partition(":")
    if sep:
        if prefix == "species" and _species_key_ok(rest):
            return ArtKind.species_illustration
        if prefix == "ui" and rest in _UI_KEYS:
            return ArtKind.interface_illustration
        if prefix == "backdrop" and _numbered(rest, BACKDROP_COUNT):
            return ArtKind.card_backdrop
        if prefix == "avatar" and _numbered(rest, AVATAR_CANDIDATES):
            return ArtKind.avatar
        if prefix == "splash" and _numbered(rest, SPLASH_CANDIDATES):
            return ArtKind.splash
    raise ValidationFailed("key", "invalid_key")


class ArtAsset(BaseModel):  # one version of one key: one art_assets row
    model_config = ConfigDict(frozen=True)

    asset_id: ArtAssetId
    key: AssetKey
    version: int  # 1, 2, ... per key
    kind: ArtKind
    style_version: str
    state: ArtState
    sha256: str | None  # None when failed
    cost_usd: Decimal  # ART_IMAGE_COST_USD for a stored image; 0 when failed
    telegram_file_id: str | None
    created_at: AwareDatetime
    decided_by: MemberId | None  # the admin who approved or rejected
    decided_at: AwareDatetime | None


class ArtImage(BaseModel):  # what get() serves: an approved version
    model_config = ConfigDict(frozen=True)

    asset_id: ArtAssetId
    key: AssetKey
    version: int
    kind: ArtKind
    path: Path  # absolute, under DATA_DIR/art
    sha256: str
    width: int
    height: int
    telegram_file_id: str | None


class PendingArt(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset: ArtAsset
    path: Path  # absolute; the bot shows this file
    served_asset_id: (
        ArtAssetId | None
    )  # the approved version get() keeps serving until this one is approved
    note: str = APPROVAL_NOTE


class ArtUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    generated: int  # images stored ever (pending, approved, rejected); counts against the cap
    cap: int
    cost_usd: Decimal  # sum of cost_usd over all rows
    pending: int
    missing: int  # keys generate_missing would generate now
    key_configured: bool  # a Meta key is configured (Settings.has_meta_key)
    art_on: bool  # household setting
    generation_available: bool  # key_configured and art_on and generated < cap
    portrait_available: bool  # always False while PORTRAIT_TERMS is None


class GenerationReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    generated: tuple[ArtAsset, ...]  # new pending versions, in generation order
    failed: tuple[AssetKey, ...]  # keys whose attempt ended as a failed row
    stopped_at_cap: bool
    stopped_on_errors: bool  # provider failed for PROVIDER_FAILURE_STOP keys in a row
    usage: ArtUsage  # after the run


class ArtFileProblem(BaseModel):
    model_config = ConfigDict(frozen=True)

    asset_id: ArtAssetId
    key: AssetKey
    problem: Literal["missing", "hash_mismatch"]


class ArtStoreReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    checked: int  # rows with a file
    problems: tuple[ArtFileProblem, ...]
    ok: bool  # no problems


class ArtLibrary(Protocol):
    async def get(self, key: AssetKey) -> ArtImage | None: ...
    async def pending(self) -> tuple[PendingArt, ...]: ...
    async def approve(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset: ...
    async def reject(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset: ...
    async def generate_missing(self, actor: Actor) -> GenerationReport: ...
    async def regenerate(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset: ...
    async def restyle(self, actor: Actor) -> GenerationReport: ...
    async def usage(self) -> ArtUsage: ...
    async def disclosure(self, *, lang: Language = Language.en) -> str | None: ...
    async def set_file_id(self, asset_id: ArtAssetId, file_id: str | None) -> None: ...
    async def verify_store(self) -> ArtStoreReport: ...
