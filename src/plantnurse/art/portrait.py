"""Plant portrait: unavailable until the owner has confirmed Meta's retention terms (art.md rule 19).

A stylised edit of a household photo would send that photo to Meta. `constants.PORTRAIT_TERMS` is None,
so `stylise_portrait` raises before it touches the provider, whatever `enabled` says. No ArtLibrary
method accepts a photo; this function is the only door and it is shut. The health timeline never uses
portraits.
"""

from __future__ import annotations

from plantnurse.art import constants as C
from plantnurse.art.provider import ArtProvider

PORTRAIT_SIZE = (1024, 1024)  # starting value
PORTRAIT_SUBJECT = (
    "Redraw the supplied photo of a houseplant as a painted illustration in this style."
)


class PortraitUnavailable(Exception):
    """The portrait option is not available; no photo has been sent anywhere."""


def portrait_available() -> bool:
    return C.PORTRAIT_TERMS is not None


def portrait_option_text() -> str:
    """What the option shows: the waiting line, or (once the owner set the terms) the quoted terms."""
    terms = C.PORTRAIT_TERMS
    if terms is None:
        return C.PORTRAIT_UNAVAILABLE_TEXT
    return (
        "Your plant photo is sent to Meta to be redrawn. "
        f'Meta\'s terms, read on {terms.checked_on.isoformat()}: "{terms.quote}" ({terms.url})'
    )


async def stylise_portrait(provider: ArtProvider, photo: bytes, *, enabled: bool) -> bytes:
    if C.PORTRAIT_TERMS is None or not enabled:
        raise PortraitUnavailable(C.PORTRAIT_UNAVAILABLE_TEXT)
    prompt = f"{C.STYLE_PROMPT}\n\nSubject: {PORTRAIT_SUBJECT}"
    return await provider.generate(prompt, PORTRAIT_SIZE, photo)
