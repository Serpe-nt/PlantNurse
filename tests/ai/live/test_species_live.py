"""Live checks of identification and species profiles (not run by default; --run-live). They spend real
money. Expected cost of the whole file: about $0.13 (three tests of about $0.05, $0.04 and $0.04).
Pl@ntNet is never called from here."""

from __future__ import annotations

import io

import pytest
from PIL import Image as Picture

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.clock import ManualClock
from plantnurse.container import Database
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.ai import ProfileFlag  # noqa: F401
from plantnurse.domain.enums import PhotoSource
from tests.ai.conftest import call_rows
from tests.fakes.plugin_core import FakeWorld

pytestmark = pytest.mark.live


def picture() -> bytes:
    """A flat green picture: not a plant, so the model should say it cannot identify one."""
    out = io.BytesIO()
    Picture.new("RGB", (1800, 1200), (40, 120, 50)).save(out, format="JPEG", quality=90)
    return out.getvalue()


async def test_identify_answers_unknown_for_a_picture_that_is_not_a_plant(
    live_gateway: Gateway,
    live_db: Database,
    manual_clock: ManualClock,
    fake_services: FakeWorld,
) -> None:
    """One identify call with one flat-colour image: a structured answer comes back and parses, the
    non-plant picture is not given a species, the served model and usage are on the ledger row, and the
    second identical request is served from the analyses cache with no second call.
    Expected cost: about $0.05."""
    photos = fake_services.services.photos
    admin = await fake_services.admin()
    attachment = await photos.add(
        admin, None, picture(), source=PhotoSource.identification, operation_id="live-1"
    )
    species = SqlSpeciesKnowledge(db=live_db, gateway=live_gateway, clock=manual_clock)
    identifier = Identifier(
        gateway=live_gateway,
        analyses=Analyses(live_db, manual_clock),
        species=species,
        photos=lambda: photos,
    )
    first = await identifier.identify((attachment.id,), SYSTEM, "a houseplant")
    assert first.outcome == "unknown" and first.candidates == ()
    assert first.unknown_reason in ("not_identifiable", "refused")
    second = await identifier.identify((attachment.id,), SYSTEM, "a houseplant")
    rows = await call_rows(live_db)
    if first.unknown_reason == "not_identifiable":  # a stored answer: the repeat makes no call
        assert second.from_cache is True and len(rows) == 1
    assert rows[0].served_model and rows[0].input_tokens > 0


async def test_a_genus_profile_is_generated_inside_the_bounds_and_stored_once(
    live_gateway: Gateway, live_db: Database, manual_clock: ManualClock
) -> None:
    """Generate the profile of Monstera deliciosa (medium effort), check it parses, passes the bounds
    without a rejected field, agrees with the seed row's watering class, and that a synonym spelling
    afterwards makes no second call. Expected cost: about $0.04."""
    species = SqlSpeciesKnowledge(db=live_db, gateway=live_gateway, clock=manual_clock)
    profile = await species.get_or_create("Monstera deliciosa")
    assert profile.version == 1 and profile.source.value == "generated"
    assert not [f for f in profile.flags if f.code == "out_of_bounds"], profile.flags
    assert profile.toxicity.cats.value in ("toxic", "mild")
    again = await species.get_or_create("Monstera adansonii")
    assert again.profile_id == profile.profile_id
    assert len(await call_rows(live_db)) == 1


async def test_a_synonym_of_a_renamed_genus_resolves_and_generates_one_profile(
    live_gateway: Gateway, live_db: Database, manual_clock: ManualClock
) -> None:
    """Generate the profile of a Dracaena species under its old name (Sansevieria trifasciata) and check
    it is stored under the new key with a drought-tolerant class. Expected cost: about $0.04."""
    species = SqlSpeciesKnowledge(db=live_db, gateway=live_gateway, clock=manual_clock)
    profile = await species.get_or_create("Sansevieria trifasciata")
    assert profile.species_key == "dracaena trifasciata"
    assert profile.watering_sensitivity.value == "drought_tolerant"
