"""Acceptance 10: the portrait path is shut while PORTRAIT_TERMS is None."""

from __future__ import annotations

import inspect
from datetime import date

import pytest

from plantnurse.art import constants as C
from plantnurse.art.portrait import (
    PortraitUnavailable,
    portrait_available,
    portrait_option_text,
    stylise_portrait,
)
from plantnurse.art.service import ArtService
from tests.art import images
from tests.art.arrange import ArtWorld, ScriptedProvider

PHOTO = images.good((64, 64), "household photo")


def test_the_terms_are_unset() -> None:
    assert C.PORTRAIT_TERMS is None
    assert portrait_available() is False
    assert portrait_option_text() == "Waiting for Meta's data-retention terms."


async def test_with_the_flag_on_nothing_reaches_the_provider() -> None:
    spy = ScriptedProvider()
    for enabled in (True, False):
        with pytest.raises(PortraitUnavailable):
            await stylise_portrait(spy, PHOTO, enabled=enabled)
    assert spy.calls == 0 and spy.references == []


async def test_no_library_method_takes_a_photo_and_the_library_never_sends_one(
    world: ArtWorld,
) -> None:
    for name, method in inspect.getmembers(ArtService, inspect.isfunction):
        if name.startswith("_"):
            continue
        params = set(inspect.signature(method).parameters)
        assert not params & {"photo", "attachment", "attachment_id", "reference", "image"}, name
    await world.service.generate_missing(world.admin)
    assert world.provider.references == [None] * world.provider.calls
    assert (await world.service.usage()).portrait_available is False


async def test_when_the_owner_sets_the_terms_the_option_quotes_them_and_says_the_photo_is_sent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    terms = C.PortraitTerms(
        quote="a quoted term", url="https://example.invalid/terms", checked_on=date(2027, 1, 2)
    )
    monkeypatch.setattr(C, "PORTRAIT_TERMS", terms)
    text = portrait_option_text()
    assert "a quoted term" in text and "https://example.invalid/terms" in text
    assert "2027-01-02" in text and "sent to Meta" in text
    spy = ScriptedProvider()
    assert await stylise_portrait(spy, PHOTO, enabled=True)
    assert spy.references == [PHOTO]
    with pytest.raises(PortraitUnavailable):  # the flag still has to be on
        await stylise_portrait(spy, PHOTO, enabled=False)
