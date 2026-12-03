"""Criteria 20 and 21: the constants are pinned to their version; register() registers nothing."""

from __future__ import annotations

from typing import Any

import pytest

import plantnurse.light as light
from plantnurse.light import constants as geometry
from plantnurse.light import integration
from plantnurse.light.integration import constants as K

# Fingerprint of light/integration/constants.py for each INTEGRATION_VERSION. Change a value without
# bumping the version and this fails; bump the version and add the new fingerprint here.
PINNED = {"1": "411b5b3ec14db51f69f24f6a5030b895abe3675d1d82bea54e452b1ad345b3e2"}


def test_constants_are_pinned_to_their_version() -> None:
    assert K.INTEGRATION_VERSION in PINNED, "INTEGRATION_VERSION was bumped: pin its fingerprint"
    assert K.constants_fingerprint() == PINNED[K.INTEGRATION_VERSION], (
        "a value in light/integration/constants.py changed: bump INTEGRATION_VERSION and pin the new fingerprint"
    )


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PHOTON_PER_JOULE_BEAM", 2.1),
        ("SUN_HOUR_DNI_WM2", 119.0),
        ("SCORCH_MOVE_WINDOW_DAYS", 20),
        ("EXCEEDANCE_THRESHOLDS_UMOL", (300.0, 500.0, 801.0)),
        ("SCORCH_THRESHOLD_UMOL", {"none": 300.0, "low": 500.0, "medium": 801.0}),
    ],
)
def test_changing_any_constant_changes_the_fingerprint(
    monkeypatch: pytest.MonkeyPatch, name: str, value: Any
) -> None:
    before = K.constants_fingerprint()
    monkeypatch.setattr(K, name, value)
    assert K.constants_fingerprint() != before


def test_the_version_is_not_part_of_the_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    before = K.constants_fingerprint()
    monkeypatch.setattr(K, "INTEGRATION_VERSION", "99")
    assert (
        K.constants_fingerprint() == before
    )  # bumping the version needs a new pin, not a new hash


def test_model_key_joins_the_three_versions() -> None:
    assert (
        K.model_key()
        == f"m{geometry.MODEL_VERSION}.c{geometry.CONSTANTS_VERSION}.i{K.INTEGRATION_VERSION}"
    )
    assert K.model_key().startswith(geometry.model_key())
    assert integration.model_key() == K.model_key()
    assert (
        geometry.model_key() == f"m{geometry.MODEL_VERSION}.c{geometry.CONSTANTS_VERSION}"
    )  # T11's, untouched


class Untouchable:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"register touched the container: {name}")


def test_register_registers_nothing() -> None:
    integration.register(Untouchable())  # type: ignore[arg-type]


def test_light_register_discovers_and_calls_integration_register(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(integration, "register", calls.append)
    container = Untouchable()
    light.register(container)  # type: ignore[arg-type]
    assert calls == [container]
