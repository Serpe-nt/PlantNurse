"""Identification of an unknown plant from one to three stored photos (route `identify`).

The signature is that of `PlantIntelligence.identify`; T25 composes it into the full protocol. Reuse before
calling: the analyses cache answers a repeat of the same ordered images, caption, model, effort, prompt
versions and schema without an API call. A refused, truncated or invalid answer is `unknown` with the
reason (the non-model path the design relies on); an outage propagates. Pl@ntNet, when active, is a second
source merged into the candidates by genus; its answers are not cached.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Final

from plantnurse.ai.analyses import Analyses, AnalysisKey
from plantnurse.ai.errors import DateGuardViolation
from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import Binding, Gateway
from plantnurse.ai.images import RouteImages, fetch
from plantnurse.ai.late import Late
from plantnurse.ai.layout import Parts, latest_prompt, load_prompt
from plantnurse.ai.plantnet import MIN_SCORE, PlantNet, PlantNetHit
from plantnurse.ai.routes import FENCE_CAPS, PROMPT_SHARED, ROUTES
from plantnurse.ai.schemas import identify as schema
from plantnurse.domain.actor import SYSTEM, Actor
from plantnurse.domain.ai import (
    AiFailureKind,
    Identification,
    IdentificationCandidate,
    IdentifyOutput,
    PhotoView,
    RouteSpec,
    SpeciesKnowledge,
)
from plantnurse.domain.enums import ActorKind, PotSize, Route, ViewType
from plantnurse.domain.errors import NotFound, PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AttachmentId, SpeciesKey
from plantnurse.domain.services import Photos

logger = logging.getLogger(__name__)

MAX_PHOTOS: Final = 3  # one to three photos of one plant (contract)
NO_CAPTION: Final = "No caption."
_ALLOWED = (ActorKind.admin, ActorKind.helper, ActorKind.system)


def _reason(outcome: str) -> AiFailureKind:
    return (
        "refused"
        if outcome == "refused"
        else "truncated"
        if outcome == "truncated"
        else "invalid_output"
    )


def genus_of(key: str) -> str:
    return key.split(" ")[0]


def merge_plantnet(
    candidates: Sequence[IdentificationCandidate], hits: Sequence[tuple[PlantNetHit, SpeciesKey]]
) -> tuple[IdentificationCandidate, ...]:
    """Merge Pl@ntNet's hits (best first) into the candidates by genus: `both` when its hit of the genus
    scores at least MIN_SCORE, `plantnet` for a genus only it names (its best species, at or above
    MIN_SCORE). Claude's candidates come first; Pl@ntNet-only ones follow by their own score (its scores
    are never ranked against Claude confidences); at most three."""
    best: dict[str, tuple[PlantNetHit, SpeciesKey]] = {}
    for hit, key in hits:
        best.setdefault(genus_of(key), (hit, key))
    merged = [
        c.model_copy(update={"source": "both"})
        if (agreed := best.get(genus_of(c.species_key))) and agreed[0].score >= MIN_SCORE
        else c
        for c in candidates
    ]
    known = {genus_of(c.species_key) for c in candidates}
    only = sorted(
        ((g, h, k) for g, (h, k) in best.items() if g not in known and h.score >= MIN_SCORE),
        key=lambda t: -t[1].score,
    )
    for _, hit, key in only:
        merged.append(
            IdentificationCandidate(
                species_key=key,
                scientific_name=hit.scientific_name,
                genus=hit.genus,
                common_name=hit.common_name,
                confidence=hit.score,
                features_seen=(),
                look_alikes=(),
                source="plantnet",
            )
        )
    return tuple(merged[:3])


class Identifier:
    def __init__(
        self,
        *,
        gateway: Gateway,
        analyses: Analyses,
        species: SpeciesKnowledge,
        photos: Callable[[], Photos],
        plantnet: PlantNet | None = None,
        late: Late | None = None,
        routes: Mapping[Route, RouteSpec] = ROUTES,
        binding: Binding | None = None,
    ) -> None:
        self._gateway = gateway
        self._analyses = analyses
        self._species = species
        self._photos = photos
        self._plantnet = plantnet
        self._late = late or Late(analyses)  # only its per-key lock is used here
        self._spec = routes[Route.identify]
        self._binding = binding or Binding(
            load_prompt(PROMPT_SHARED), latest_prompt(self._spec.prompt_name), schema.OUTPUT_MODEL
        )

    async def identify(
        self, attachment_ids: tuple[AttachmentId, ...], actor: Actor, caption: str | None = None
    ) -> Identification:
        if actor.kind not in _ALLOWED:
            raise PermissionDenied("identify", actor.kind)
        ids = tuple(attachment_ids)
        if not 1 <= len(ids) <= MAX_PHOTOS or len(set(ids)) != len(ids):
            raise ValidationFailed("attachment_ids", "count")
        photos = self._photos()
        images = await fetch(photos, ids, Route.identify, {Route.identify: self._spec})
        text = (caption or "").strip() or None
        key = AnalysisKey(
            route=Route.identify,
            model=self._spec.model,
            effort=self._spec.effort,
            prompt_shared=self._binding.a.version,
            prompt_route=self._binding.r.version,
            schema_hash=schema.wire()[1],
            image_hashes=images.hashes,
            caption=text,
        )
        # one call per key: a second caller finds the stored answer
        async with self._late.lock(key):
            stored = await self._analyses.get(key)
            if stored is not None:
                out = IdentifyOutput.model_validate(stored.result)
                return await self._answer(
                    photos, ids, images, out, stored.served_model, from_cache=True
                )
            parts = Parts(
                images=images.images,
                input_text=NO_CAPTION
                if text is None
                else fence("caption", "user", text, FENCE_CAPS["caption"]),
            )
            try:
                result = await self._gateway.run(
                    Route.identify,
                    parts,
                    binding=self._binding,
                    postprocess=schema.clamp(len(ids)),
                )
            except (
                DateGuardViolation
            ):  # a bug in a prompt or the layout: log it and take the non-model path
                logger.error("identify request refused by the date guard")
                return self._unknown(ids, "invalid_output", None)
            answer = result.output
            if not result.ok or not isinstance(answer, IdentifyOutput):
                return self._unknown(ids, _reason(result.outcome), result.served_model)
            if result.served_model == self._spec.model and not result.fallback_served:
                await self._analyses.put(
                    key, answer.model_dump(mode="json"), result.served_model or ""
                )
            return await self._answer(
                photos, ids, images, answer, result.served_model, from_cache=False
            )

    # -- helpers ---------------------------------------------------------------------------------
    @staticmethod
    def _unknown(
        ids: tuple[AttachmentId, ...], reason: AiFailureKind, served_model: str | None
    ) -> Identification:
        return Identification(
            outcome="unknown",
            candidates=(),
            unknown_reason=reason,
            health_observations=(),
            visible_problems=False,
            pot_estimate=PotSize.unknown,
            views=tuple(PhotoView(attachment_id=a, view_type=ViewType.unknown) for a in ids),
            photo_advice=None,
            plantnet_consulted=False,
            from_cache=False,
            served_model=served_model,
        )

    async def _answer(
        self,
        photos: Photos,
        ids: tuple[AttachmentId, ...],
        images: RouteImages,
        out: IdentifyOutput,
        served_model: str | None,
        *,
        from_cache: bool,
    ) -> Identification:
        views = tuple(
            PhotoView(attachment_id=a, view_type=v)
            for a, v in zip(ids, out.view_types, strict=True)
        )
        await self._record_views(photos, views)
        candidates: list[IdentificationCandidate] = []
        for c in out.candidates if out.identifiable else ():
            key = await self._species.resolve(c.scientific_name)
            # two synonyms of one species are one picker option: the first (highest confidence) wins
            if key is not None and all(x.species_key != key for x in candidates):
                candidates.append(
                    IdentificationCandidate(
                        species_key=key,
                        scientific_name=c.scientific_name.strip(),
                        genus=c.genus.strip() or genus_of(key).capitalize(),
                        common_name=c.common_name,
                        confidence=c.confidence,
                        features_seen=c.features_seen,
                        look_alikes=c.look_alikes,
                        source="claude",
                    )
                )
        consulted = False
        merged = tuple(candidates)
        if merged and self._plantnet is not None:
            found = await self._plantnet.identify(images.images)
            if found is not None:  # consulted, whether or not it named anything
                consulted = True
                keyed = [
                    (h, k) for h in found if (k := await self._species.resolve(h.scientific_name))
                ]
                merged = merge_plantnet(merged, keyed)
        identified = bool(merged)
        return Identification(
            outcome="identified" if identified else "unknown",
            candidates=merged,
            unknown_reason=None if identified else "not_identifiable",
            health_observations=out.health_observations,
            visible_problems=out.visible_problems,
            pot_estimate=out.pot_estimate,
            views=views,
            photo_advice=out.photo_advice,
            plantnet_consulted=consulted,
            from_cache=from_cache,
            served_model=served_model,
        )

    @staticmethod
    async def _record_views(photos: Photos, views: Sequence[PhotoView]) -> None:
        """Give each attachment still of unknown view type the model's view (system actor, no event)."""
        for view in views:
            if view.view_type is ViewType.unknown:
                continue
            try:
                if (await photos.attachment(view.attachment_id)).view_type is ViewType.unknown:
                    await photos.set_view_type(SYSTEM, view.attachment_id, view.view_type)
            except NotFound:  # deleted while the model was answering
                logger.info("identify: attachment gone before its view type was recorded")
