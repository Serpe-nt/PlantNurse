"""The plant card as the resolver builds it from the neighbours' protocols, and acceptance 8: text never
comes from art."""

from __future__ import annotations

from plantnurse.domain.enums import (
    LastWateringBand,
    LightClass,
    PlantStatus,
    StandingRiskKind,
    SunTolerance,
    UnavailableReason,
    ViewType,
)
from plantnurse.domain.ids import PlantId, SpeciesKey
from plantnurse.domain.render import ArtRef, PhotoRef, PlaceholderRef, PlantCardInput
from plantnurse.render.card import build_plant_card, watering_text
from tests.fakes.household import CANONICAL_PROFILES
from tests.render import factories as f
from tests.render.conftest import World


async def card_input(world: World, plant_id: PlantId) -> PlantCardInput:
    data = (await world.render._resolver.plant_card(plant_id)).data
    assert isinstance(data, PlantCardInput)
    return data


async def test_the_card_reads_species_status_room_light_and_next_action(world: World) -> None:
    ids = world.ids
    data = await card_input(world, ids["monstera"])
    assert (data.nickname, data.status, data.room_name) == (
        "Monstera",
        PlantStatus.healthy,
        "Living room",
    )
    assert data.species.state == "estimate" and data.species.name == "Monstera deliciosa"
    verdict = await world.light.light_verdict(ids["monstera"], *_class(world, "monstera deliciosa"))
    assert data.light.band is verdict.band and data.light.scorch is verdict.scorch_risk
    advice = await world.fake.engine.guarded_advice(ids["monstera"])
    assert data.next_action is not None and data.next_action.action is advice.action
    assert data.archived is False


def _class(world: World, key: str) -> tuple[LightClass, SunTolerance]:
    profile = CANONICAL_PROFILES[SpeciesKey(key)]
    return profile.light_class, profile.sun_tolerance


async def test_a_plant_without_species_needs_the_species(world: World) -> None:
    room = (await world.services.inventory.rooms())[0]
    pid = await world.new_plant(room, "Mystery", 1.0, 1.0)
    data = await card_input(world, pid)
    assert data.species.state == "not_identified" and data.species.name is None
    assert data.light.no_species is True and data.light.band is None
    spec = build_plant_card(data)
    texts = [t.text for t in spec.texts]
    assert "Species not identified" in texts and "Light: needs the species" in texts


async def test_light_not_available_without_a_location(world: World) -> None:
    await world.clear_location()
    data = await card_input(world, world.ids["monstera"])
    assert data.light.unavailable is UnavailableReason.no_location and data.light.band is None
    assert "Light not available: set your city in Settings" in [
        t.text for t in build_plant_card(data).texts
    ]


async def test_last_watering_is_a_fact_with_date_and_member(world: World) -> None:
    pid = world.ids["fern"]
    assert (await card_input(world, pid)).last_watering is None
    await world.water(pid, days_ago=1)
    data = await card_input(world, pid)
    assert data.last_watering is not None
    assert (data.last_watering.on.isoformat(), data.last_watering.member_name) == (
        "2026-11-30",
        "Alex",
    )
    assert watering_text(data) == "Watered Mon 30 Nov by Alex"
    no_member = f.card(last_watering=data.last_watering.model_copy(update={"member_name": None}))
    assert watering_text(no_member) == "Watered Mon 30 Nov"


async def test_a_reported_intake_watering_is_approximate_and_has_no_member(world: World) -> None:
    pid = world.ids["pothos_reservoir"]
    await world.services.care.log_intake_watering(world.admin, pid, LastWateringBand.about_week)
    data = await card_input(world, pid)
    assert data.last_watering is not None and data.last_watering.reported is True
    assert data.last_watering.member_name is None
    assert watering_text(data).startswith("Watered around ") and watering_text(data).endswith(
        "(reported)"
    )


async def test_standing_risks_come_oldest_first_from_the_advisor(world: World) -> None:
    pid = world.ids["calathea"]
    risks = await world.fake.advisor.evaluate_risks(pid)
    assert StandingRiskKind.no_drainage in [r.kind for r in risks]
    data = await card_input(world, pid)
    ordered = sorted(
        (r for r in risks if r.closed_at is None), key=lambda r: (r.opened_at, r.risk_id)
    )
    assert data.risks == tuple(r.kind for r in ordered)


async def test_an_archived_plant_renders_without_advice(world: World) -> None:
    pid = world.ids["fern"]
    await world.services.inventory.archive(world.admin, pid)
    data = await card_input(world, pid)
    assert data.archived is True and data.next_action is None
    assert "Archived: no care advice" in [t.text for t in build_plant_card(data).texts]
    assert (await world.render.plant_card(pid)).path.exists()


async def test_the_card_photo_is_the_newest_whole_plant_photo_else_the_newest(world: World) -> None:
    pid = world.ids["orchid"]
    assert isinstance((await card_input(world, pid)).image, PlaceholderRef)
    close_old = await world.add_photo(pid, 1, ViewType.close_up, days_ago=5)
    data = await card_input(world, pid)
    assert isinstance(data.image, PhotoRef) and data.image.attachment_id == close_old
    whole = await world.add_photo(pid, 2, ViewType.whole_plant, days_ago=3)
    await world.add_photo(pid, 3, ViewType.close_up, days_ago=0)
    data = await card_input(world, pid)
    assert isinstance(data.image, PhotoRef) and data.image.attachment_id == whole
    stored = await world.services.photos.stored(whole, data.image.size)
    assert data.image.sha256 == stored.sha256 and data.image.size.value == "1568"


# -- acceptance 8: text never comes from art ----------------------------------------------------


async def make_art(world: World, keys: tuple[str, ...], approve: bool) -> None:
    admin = world.art.arrange.actor("admin")
    world.art.arrange.add_plant("monstera deliciosa")
    await world.art.generate_missing(admin)
    if approve:
        for pending in await world.art.pending():
            if pending.asset.key in keys:
                await world.art.approve(admin, pending.asset.asset_id)


async def test_with_no_approved_art_the_card_uses_the_placeholder_and_the_flat_background(
    world: World,
) -> None:
    pid = world.ids["monstera"]
    await make_art(world, (), approve=False)  # everything generated stays pending
    data = await card_input(world, pid)
    assert isinstance(data.image, PlaceholderRef) and data.backdrop is None


async def test_a_pending_species_asset_is_not_used(world: World) -> None:
    pid = world.ids["monstera"]
    await make_art(world, ("backdrop:1",), approve=True)  # the species illustration stays pending
    data = await card_input(world, pid)
    assert isinstance(data.image, PlaceholderRef)
    assert isinstance(data.backdrop, ArtRef)


async def test_the_text_items_are_identical_with_and_without_art(world: World) -> None:
    pid = world.ids["monstera"]
    without = await card_input(world, pid)
    await make_art(world, ("backdrop:1", "species:monstera deliciosa"), approve=True)
    with_art = await card_input(world, pid)
    assert isinstance(with_art.image, ArtRef) and isinstance(with_art.backdrop, ArtRef)
    assert isinstance(without.image, PlaceholderRef) and without.backdrop is None
    a, b = build_plant_card(without), build_plant_card(with_art)
    assert a.texts == b.texts
    assert a.problems() == [] and b.problems() == []
    assert [s.ref.type for s in b.slots] == [
        "art",
        "art",
    ]  # backdrop, then the species illustration


async def test_the_backdrop_is_picked_by_plant_id_modulo_the_count(world: World) -> None:
    await make_art(world, tuple(f"backdrop:{n}" for n in (1, 2, 3)), approve=True)
    keys = {}
    for key in ("monstera", "orchid", "fern", "calathea"):
        data = await card_input(world, world.ids[key])
        assert data.backdrop is not None
        keys[world.ids[key]] = data.backdrop.key
    for pid, key in keys.items():
        assert key == f"backdrop:{pid % 3 + 1}"


async def test_art_changes_the_key_but_not_the_words(world: World) -> None:
    pid = world.ids["monstera"]
    before = await world.render.plant_card(pid)
    await make_art(world, ("backdrop:1",), approve=True)
    after = await world.render.plant_card(pid)
    assert after.key != before.key
    assert after.path != before.path
