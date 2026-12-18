"""Registers T21: species knowledge, the analyses cache, identification, Pl@ntNet and the synonym loader.

Services (photos, household) belong to other packages and are resolved when a call is made, not here.
T25 composes `Identifier` into PlantIntelligence and uses `Analyses`; both are provided under their own types.
"""

from __future__ import annotations

from datetime import datetime

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.plantnet import PlantNet
from plantnurse.ai.schemas.species import GENERIC_KEY
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.container import Container, Interval
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.events import SpeciesSetEvent
from plantnurse.domain.services import Household, Inventory, Photos

RETRY_PROFILES_EVERY_S = (
    3600  # starting value: how often plants whose species has no stored profile are retried
)


def register(container: Container) -> None:
    species = SqlSpeciesKnowledge(
        db=container.db, gateway=container.get(Gateway), clock=container.clock
    )
    analyses = Analyses(container.db, container.clock)

    def plantnet_key() -> str | None:
        key = container.settings.plantnet_api_key
        return key.get_secret_value() if key is not None else None

    async def plantnet_on() -> bool:
        if not container.has(Household):
            return False
        return (await container.get(Household).settings()).plantnet_on

    identifier = Identifier(
        gateway=container.get(Gateway),
        analyses=analyses,
        species=species,
        photos=lambda: container.get(Photos),
        plantnet=PlantNet(api_key=plantnet_key, enabled=plantnet_on),
    )
    container.provide(SpeciesKnowledge, species)
    container.provide(Analyses, analyses)
    container.provide(Identifier, identifier)
    container.on_startup(species.load_synonyms)

    async def pregenerate_profile(event: SpeciesSetEvent) -> None:
        if (
            event.species_key is not None
        ):  # get_or_create never raises an AI error; an outage stores nothing
            await species.get_or_create(str(event.species_key))

    container.events.subscribe(SpeciesSetEvent, "ai.pregenerate_profile", pregenerate_profile)

    async def retry_missing_profiles(_now: datetime) -> None:
        await sweep_missing_profiles(species, container)

    container.jobs.add(
        "ai.retry_profiles", Interval(RETRY_PROFILES_EVERY_S), (), retry_missing_profiles
    )


async def sweep_missing_profiles(species: SqlSpeciesKnowledge, container: Container) -> int:
    """An outage at species-set time stores nothing (ai-routes.md SpeciesKnowledge rule 8) and the outbox
    gives up after minutes, so this sweep is the 'next call': every key a live plant uses that has no stored
    profile gets get_or_create. It stops at the first outage (the API is still down: one probe per sweep, not
    one failed call per key) but goes on past a key the service refuses or rejects, which would otherwise starve
    every later key on every run. Returns how many profiles it stored."""
    if not container.has(Inventory):
        return 0
    plants = await container.get(Inventory).plants()
    stored = 0
    for key in sorted({p.species_key for p in plants if p.species_key}):
        if await species.get(key) is not None or await species.resolve(str(key)) == GENERIC_KEY:
            continue
        profile, outage = await species.ensure(str(key))
        if outage:
            break
        if profile.profile_id is not None:
            stored += 1
    return stored
