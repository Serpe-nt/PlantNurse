"""Registers T21: species knowledge, the analyses cache, identification, Pl@ntNet and the synonym loader.

Services (photos, household) belong to other packages and are resolved when a call is made, not here.
T25 composes `Identifier` into PlantIntelligence and uses `Analyses`; both are provided under their own types.
"""

from __future__ import annotations

from plantnurse.ai.analyses import Analyses
from plantnurse.ai.gateway import Gateway
from plantnurse.ai.identify import Identifier
from plantnurse.ai.plantnet import PlantNet
from plantnurse.ai.species import SqlSpeciesKnowledge
from plantnurse.container import Container
from plantnurse.domain.ai import SpeciesKnowledge
from plantnurse.domain.events import SpeciesSetEvent
from plantnurse.domain.services import Household, Photos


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
