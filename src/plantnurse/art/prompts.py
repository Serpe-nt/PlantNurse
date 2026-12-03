"""Prompts: a pure function of (asset key, STYLE_VERSION). Nothing else ever enters one.

A prompt is the house style plus a constant subject. Species subjects fill one template with the
species key, reduced to letters, digits, spaces, hyphens, apostrophes and periods. No nickname,
display name, member name, room, location, note or chat text is ever an input.
"""

from __future__ import annotations

import re

from plantnurse.art import constants as C
from plantnurse.domain.art import asset_kind
from plantnurse.domain.canonical import content_hash
from plantnurse.domain.enums import ArtKind

_UNSAFE = re.compile(r"[^a-z0-9 '.\-]")


def _species_text(species_key: str) -> str:
    cleaned = " ".join(_UNSAFE.sub(" ", species_key).split())
    return cleaned or C.SPECIES_FALLBACK


def subject_for(key: str) -> str:
    """The scene description of a key; ValidationFailed("key", ...) when the key breaks the grammar."""
    kind = asset_kind(key)
    _, _, rest = key.partition(":")
    if kind is ArtKind.species_illustration:
        return C.SPECIES_SUBJECT.format(species=_species_text(rest))
    if kind is ArtKind.interface_illustration:
        return C.UI_SUBJECTS[rest]
    numbered = {
        ArtKind.card_backdrop: C.BACKDROP_SUBJECTS,
        ArtKind.avatar: C.AVATAR_SUBJECTS,
        ArtKind.splash: C.SPLASH_SUBJECTS,
    }[kind]
    return numbered[int(rest) - 1]


def prompt_for(key: str) -> str:
    return f"{C.STYLE_PROMPT}\n\nSubject: {subject_for(key)}"


def prompt_hash(prompt: str, style_version: str) -> str:
    """art_assets.prompt_hash (art.md rule 16)."""
    return content_hash({"style_version": style_version, "prompt": prompt})
