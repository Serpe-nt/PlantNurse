"""Constants of the art package. One line of note each; starting values are marked.

Meta facts below were read in Meta's developer documentation on 2026-12-03 (https://dev.meta.ai/docs,
.../docs/image-generation, .../docs/authentication, .../docs/error-handling,
.../docs/pricing-rate-limits, .../docs/api-reference/images/schemas).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Final

# -- house style ---------------------------------------------------------------------------------

# Names the house style. Bump it to restyle: existing assets keep being served until restyle() runs.
STYLE_VERSION: Final = "house-1"

# One style for every asset. It forbids lettering of any kind; the subject is added after it.
STYLE_PROMPT: Final = (
    "A hand-painted gouache illustration in one calm, cohesive house style: a soft muted botanical "
    "palette of sage green, warm terracotta, cream and dusty blue, gentle paper grain, rounded simple "
    "shapes, soft diffuse light, generous empty space, centred composition. "
    "The picture contains no text, no letters, no numbers, no writing of any kind, no signs, no labels, "
    "no logos, no watermarks, no signatures and no people."
)

# The one template for species subjects, filled with the species key (the only variable part).
SPECIES_SUBJECT: Final = (
    "One healthy {species} houseplant in a plain terracotta pot, shown whole against a plain pale "
    "background."
)
SPECIES_FALLBACK: Final = "leafy"  # used when a species key has no usable characters

# Subjects of interface illustrations, by "<area>.<name>" (art.md UI_ASSETS). Scenery only.
UI_SUBJECTS: Final[dict[str, str]] = {
    "onboarding.welcome": "A cheerful group of small potted houseplants on a sunny windowsill, warm and welcoming.",
    "onboarding.city": "A tiny leafy sprout beside a round yellow sun above a gentle skyline of soft rooftops.",
    "onboarding.room": "An empty cosy corner with a sunny window casting a soft patch of light on the floor, one small plant waiting.",
    "onboarding.first_plant": "A single new potted plant being gently set on a wooden table, a small watering can beside it.",
    "onboarding.members": "Two pairs of friendly hands sharing the care of one small potted plant.",
    "tour.about": "A thoughtful potted plant with a small magnifying glass leaning against its pot.",
    "tour.messages": "A small plant beside an open empty envelope and a tiny brass bell, calm and quiet.",
    "tour.switches": "A potted plant next to three simple round dials with no markings on them.",
    "empty.plants": "An empty terracotta pot on a shelf, fresh soil ready, a small trowel beside it.",
    "empty.rooms": "An empty wooden shelf beside a bright window, soft light, no plants yet.",
    "empty.today": "A relaxed plant resting in a quiet patch of sun, everything calm.",
    "empty.triage": "A thriving plant with glossy green leaves, calm and reassuring.",
    "empty.photos": "An empty plain picture frame leaning against a potted plant, nothing inside the frame.",
    "empty.report": "A neat stack of blank paper sheets with a pencil beside a potted plant, nothing written on them.",
}

# Subjects of card backdrops, avatar candidates and splash candidates, by number (1-based).
BACKDROP_SUBJECTS: Final[tuple[str, ...]] = (
    "A soft abstract backdrop of large overlapping leaf shapes in pale sage green, blurred and low in contrast, empty centre.",
    "A soft abstract backdrop of warm cream paper with faint terracotta arch shapes, low in contrast, empty centre.",
    "A soft abstract backdrop of dusty blue and green watercolour washes with faint leaf silhouettes, empty centre.",
)
AVATAR_SUBJECTS: Final[tuple[str, ...]] = (
    "A friendly round-leaved sprout in a small terracotta pot, centred, simple pale background, icon style.",
    "A small watering can with a single green leaf sprouting from its spout, centred, simple pale background, icon style.",
    "A single large glossy leaf on a short stem, centred, simple pale background, icon style.",
)
SPLASH_SUBJECTS: Final[tuple[str, ...]] = (
    "Tall trailing vines and large leaves framing an empty centre, vertical composition, soft light.",
    "A tall shelf of potted plants of different sizes at the bottom, a large calm empty sky above, vertical composition.",
)

# -- provider (Meta Model API) -------------------------------------------------------------------

META_BASE_URL: Final = "https://api.meta.ai/v1"  # docs: "Base URL: https://api.meta.ai/v1"
META_MODEL_ID: Final = "muse-image-1.0"  # docs: Muse Image model ID
META_GENERATIONS_PATH: Final = "/images/generations"  # prompt in, JSON out
META_EDITS_PATH: Final = (
    "/images/edits"  # JSON body with an "images" array carries a reference image
)
META_MODELS_PATH: Final = "/models"  # GET with the key; used by the doctor's key check only
OUTPUT_FORMAT: Final = "png"  # lossless; the docs default is webp, png and jpeg are accepted
CLIENT_NAME: Final = "art-client/1.0"  # generic User-Agent: no project name, no contact details
CONNECT_TIMEOUT_S: Final = 10.0  # starting value
READ_TIMEOUT_S: Final = 180.0  # starting value: the model plans and checks before it renders
MAX_RETRIES: Final = 3  # art.md: at most 3 retries on connection errors, timeouts, 429 and 5xx
BACKOFF_BASE_S: Final = 2.0  # doubling waits; a Retry-After header can lengthen one wait
RETRY_AFTER_CAP_S: Final = 60.0  # never wait longer than this for one retry

# -- library -------------------------------------------------------------------------------------

PROVIDER_FAILURE_STOP: Final = 3  # consecutive failed keys before a run stops (art.md rule 7)
MIN_LUMINANCE_STDEV: Final = 4.0  # 0-255 scale; below this a result counts as nearly uniform
ASPECT_TOLERANCE: Final = (
    0.01  # a result whose aspect ratio is off by more than 1 % is rejected (rule 11)
)
ART_FILE_MODE: Final = 0o600  # data directory rule: a hard link in a backup shares this mode
ART_DIR_MODE: Final = 0o700
EXTENSIONS: Final = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}  # accepted formats by detection

# -- plant portrait (unavailable) ----------------------------------------------------------------


@dataclass(frozen=True)
class PortraitTerms:
    """Meta's retention terms, quoted, with where and when they were read. Only the owner sets it."""

    quote: str
    url: str
    checked_on: date


# While None, no code path sends a household photo to Meta, whatever any flag says. Do not set it
# in code review or in a task: the owner decides after reading the terms (see the T43 report).
PORTRAIT_TERMS: PortraitTerms | None = None
PORTRAIT_UNAVAILABLE_TEXT: Final = "Waiting for Meta's data-retention terms."
