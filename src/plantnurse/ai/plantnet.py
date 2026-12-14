"""Pl@ntNet, the optional second identification source (ai-routes.md PlantIntelligence rule 3).

Active only when the API key is configured and the household switch is on. Both are read at the moment of
dispatch (after a request has waited for a free slot), so a request queued while the switch was on and
dispatched after it was turned off is never sent. With either missing, no photo leaves the server.
The API (my.plantnet.org/doc/api/identify): POST /v2/identify/{project}, images as multipart, the key as
the `api-key` query parameter, answers `results[].score` and `results[].species`; 404 means no species.
Pl@ntNet answers are never cached. The key is never logged (and the app's redactor knows it).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Final

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from plantnurse.ai.layout import Image

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
PLANTNET_URL: Final = "https://my-api.plantnet.org/v2/identify/all"  # all floras
TIMEOUT_S: Final = 20.0  # starting value: the whole call, connect to last byte
CONCURRENCY: Final = 2  # starting value: requests in flight (Pl@ntNet allows 20 per client)
NB_RESULTS: Final = 3  # starting value: species asked for
MIN_SCORE: Final = 0.1  # starting value: a Pl@ntNet-only genus below this is not offered
LANGUAGE: Final = "en"  # starting value: language of its common names


class _Named(BaseModel):
    model_config = ConfigDict(extra="ignore")
    scientificNameWithoutAuthor: str = ""  # the API's own field names


class _Species(_Named):
    genus: _Named = _Named()
    commonNames: list[str] = []


class _Result(BaseModel):
    model_config = ConfigDict(extra="ignore")
    score: float = 0.0
    species: _Species = _Species()


class _Body(BaseModel):
    model_config = ConfigDict(extra="ignore")
    results: list[_Result] = []


class PlantNetHit(BaseModel):
    model_config = ConfigDict(frozen=True)
    scientific_name: str
    genus: str
    common_name: str | None
    score: float  # 0 to 1


class PlantNet:
    def __init__(
        self,
        *,
        api_key: Callable[[], str | None],
        enabled: Callable[[], Awaitable[bool]],
        transport: httpx.AsyncBaseTransport | None = None,
        concurrency: int = CONCURRENCY,
        timeout_s: float = TIMEOUT_S,
    ) -> None:
        self._api_key = api_key
        self._enabled = enabled
        self._transport = transport
        self._slots = asyncio.Semaphore(concurrency)
        self._timeout_s = timeout_s

    async def identify(self, images: Sequence[Image]) -> tuple[PlantNetHit, ...] | None:
        """The hits (best first), `()` when Pl@ntNet found no species, or None when it was not consulted
        (no key, switch off, or the request failed: logged by type and status only)."""
        try:
            # one bound for the whole call, the wait for a free slot included (ai-routes.md Identification 3)
            async with asyncio.timeout(self._timeout_s):
                async with self._slots:
                    key = self._api_key()
                    if not key or not images or not await self._enabled():  # checked at dispatch
                        return None
                    async with httpx.AsyncClient(
                        transport=self._transport, timeout=self._timeout_s
                    ) as http:
                        response = await http.post(
                            PLANTNET_URL,
                            params={"api-key": key, "nb-results": NB_RESULTS, "lang": LANGUAGE},
                            files=[
                                ("images", (f"photo{i}", image.data, image.media_type))
                                for i, image in enumerate(images)
                            ],
                            data={"organs": ["auto"] * len(images)},
                        )
        except (
            httpx.HTTPError,
            TimeoutError,
        ) as exc:  # transport faults carry no key; log the type only
            logger.warning("plantnet request failed", extra={"error_type": type(exc).__name__})
            return None
        if response.status_code == 404:  # "Species not found": consulted, nothing to offer
            return ()
        if response.status_code != 200:
            logger.warning("plantnet refused", extra={"status": response.status_code})
            return None
        return _hits(response)


def _hits(response: httpx.Response) -> tuple[PlantNetHit, ...] | None:
    try:
        body = _Body.model_validate(response.json())
    except (ValueError, ValidationError):
        logger.warning("plantnet answer malformed")
        return None
    hits = [
        PlantNetHit(
            scientific_name=r.species.scientificNameWithoutAuthor,
            genus=r.species.genus.scientificNameWithoutAuthor
            or r.species.scientificNameWithoutAuthor.split(" ")[0],
            common_name=r.species.commonNames[0] if r.species.commonNames else None,
            score=min(max(r.score, 0.0), 1.0),
        )
        for r in body.results
        if r.species.scientificNameWithoutAuthor
    ]
    return tuple(sorted(hits, key=lambda h: -h.score))
