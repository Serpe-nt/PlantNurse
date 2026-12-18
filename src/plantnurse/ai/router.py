"""The Router: which plant is this message about, at the lowest cost (ai-routes.md Router).

Rules in order: a reply to a mapped message, the active plant, a lexical match (exact tokens, then fuzzy),
an unmapped reply (the plants it showed), then the `router` route with the roster only. The outcomes are
exactly resolved, pick, ask and general. The router reads no message map and never changes the active plant;
every call records one stage count through the ledger.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

from rapidfuzz import fuzz

from plantnurse.ai.fence import fence
from plantnurse.ai.gateway import CallContext, Gateway
from plantnurse.ai.guard_context import Ports
from plantnurse.ai.layout import Parts
from plantnurse.ai.ledger import Ledger
from plantnurse.ai.routes import FENCE_CAPS
from plantnurse.clock import Clock
from plantnurse.domain.ai import (
    Ask,
    General,
    MappedReply,
    Pick,
    Resolved,
    RouteRequest,
    RouterOutcome,
    RouterOutput,
    UnmappedReply,
)
from plantnurse.domain.enums import ActorKind, Route, RouterStage
from plantnurse.domain.errors import AIError, PermissionDenied
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import Plant, Users

logger = logging.getLogger(__name__)

# --- starting values -----------------------------------------------------------------------------
FUZZY_THRESHOLD: Final = (
    85.0  # starting value: rapidfuzz ratio (0 to 100) for a typo to count as a match
)
FUZZY_MIN_LENGTH: Final = 4  # starting value: shorter words are matched exactly only
MAX_PICK: Final = 4  # contract: a lexical pick offers at most four plants
# starting value: 30 maximal lines with their "N. " prefixes and 29 newlines stay under the 3,000-character roster cap
ROSTER_LINE_CHARS: Final = 95
# starting values: per-field budgets (nickname, species, room, spot) so a long name never cuts the room
# and spot words off; 28 + 28 + 16 + 14 + 3 separators of 3 = ROSTER_LINE_CHARS
ROSTER_FIELD_CHARS: Final = (28, 28, 16, 14)
# -------------------------------------------------------------------------------------------------

STOPWORDS: Final = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "at",
        "be",
        "can",
        "do",
        "does",
        "for",
        "how",
        "i",
        "in",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "one",
        "our",
        "plant",
        "plants",
        "please",
        "should",
        "that",
        "the",
        "there",
        "this",
        "to",
        "was",
        "what",
        "when",
        "with",
        "you",
        "а",
        "але",
        "в",
        "від",
        "він",
        "вона",
        "вони",
        "воно",
        "до",
        "для",
        "за",
        "з",
        "зі",
        "із",
        "і",
        "й",
        "її",
        "його",
        "їх",
        "як",
        "що",
        "це",
        "та",
        "то",
        "у",
        "на",
        "по",
        "про",
        "при",
        "не",
        "чи",
        "ми",
        "ти",
        "я",
        "мій",
        "моя",
        "моє",
        "мої",
        "наш",
        "наша",
        "будь",
        "ласка",
        "можна",
        "треба",
        "рослина",
        "рослини",
        "цей",
        "ця",
        "ці",
        "там",
        "тут",
        "коли",
        "чому",
        "де",
        "який",
        "яка",
        "яке",
    ]
)
# Care vocabulary the model and the member use for actions, not plant names: matched exactly only, never by
# a typo match (a "water" must not become a plant called Walter).
FUZZY_SKIP: Final = frozenset(
    [
        "water",
        "waters",
        "watered",
        "watering",
        "feed",
        "feeding",
        "fertilize",
        "fertilise",
        "fertilizer",
        "repot",
        "repotting",
        "light",
        "sunlight",
        "soil",
        "leaf",
        "leaves",
        "pot",
        "dry",
        "wet",
        "yellow",
        "spray",
        "mist",
        "prune",
        "trim",
        "drain",
        "drainage",
        "fertiliser",
        "poliv",
        "полив",
        "поливати",
        "вода",
        "воду",
        "добриво",
        "підживити",
        "пересадити",
        "листя",
        "листок",
        "світло",
        "ґрунт",
        "земля",
        "суха",
        "мокра",
        "жовтіє",
    ]
)
_WORD = re.compile(r"[^\W_]+")


def _cut(text: str, cap: int) -> str:
    return text if len(text) <= cap else text[: cap - 1] + "…"


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


@dataclass(frozen=True)
class Entry:
    plant: Plant
    names: frozenset[str]  # nickname and species words
    rooms: frozenset[str]
    line: str  # the roster line without its number


def _fuzzy(wanted: set[str], have: frozenset[str]) -> float:
    best = 0.0
    for w in wanted:
        if len(w) < FUZZY_MIN_LENGTH or w in FUZZY_SKIP:
            continue
        for h in have:
            if len(h) >= FUZZY_MIN_LENGTH:
                best = max(best, float(fuzz.ratio(w, h)))
    return best if best >= FUZZY_THRESHOLD else 0.0


def lexical(text: str, entries: list[Entry]) -> list[PlantId]:
    """The plants the text names, best first, ties by plant ID. The first tier with a hit wins: exact name
    or species words, exact room words, fuzzy name or species words, fuzzy room words."""
    wanted = {w for w in words(text) if w not in STOPWORDS}
    if not wanted:
        return []
    tiers: tuple[Callable[[Entry], float], ...] = (
        lambda e: float(len(wanted & e.names)),
        lambda e: float(len(wanted & e.rooms)),
        lambda e: _fuzzy(wanted, e.names),
        lambda e: _fuzzy(wanted, e.rooms),
    )
    for score in tiers:
        hits = sorted((-score(e), e.plant.id) for e in entries if score(e) > 0)
        if hits:
            return [PlantId(pid) for _, pid in hits]
    return []


class SqlRouter:
    def __init__(
        self,
        *,
        gateway: Gateway,
        ports: Ports,
        ledger: Callable[[], Ledger],
        users: Callable[[], Users | None],
        clock: Clock,
    ) -> None:
        self._gateway = gateway
        self._ports = ports
        self._ledger = ledger
        self._users = users
        self._clock = clock

    async def route(self, request: RouteRequest) -> RouterOutcome:
        users = self._users()
        if users is not None and (await users.member(request.member_id)).removed_at is not None:
            raise PermissionDenied("route", ActorKind.none)
        entries = await self._roster()
        if not entries:  # rule 6
            return await self._done(General(kind="general"), RouterStage.general)
        known = {e.plant.id for e in entries}
        reply, active = request.reply, request.active_plant_id
        if isinstance(reply, MappedReply) and reply.plant_id in known:  # rule 1
            return await self._done(
                Resolved(
                    kind="resolved", plant_id=reply.plant_id, stage=RouterStage.reply_mapped,
                    reply_override=reply.plant_id != active,
                ),
                RouterStage.reply_mapped,
            )  # fmt: skip
        unmapped = reply if isinstance(reply, UnmappedReply) else None
        if unmapped is None and active in known and active is not None:  # rule 2
            return await self._done(
                Resolved(
                    kind="resolved", plant_id=active, stage=RouterStage.active_plant,
                    reply_override=False,
                ),
                RouterStage.active_plant,
            )  # fmt: skip
        found = lexical(request.text, entries)  # rule 3
        if len(found) == 1:
            return await self._done(
                Resolved(
                    kind="resolved",
                    plant_id=found[0],
                    stage=RouterStage.lexical,
                    reply_override=False,
                ),
                RouterStage.lexical,
            )
        if found:
            return await self._done(
                Pick(kind="pick", candidates=tuple(found[:MAX_PICK]), reason="lexical"),
                RouterStage.pick,
            )
        if unmapped is not None:  # rule 4: never the active plant, never the model
            shown = tuple(p for p in unmapped.shown_plant_ids if p in known)
            if shown:
                return await self._done(
                    Pick(kind="pick", candidates=shown, reason="shown"), RouterStage.pick
                )
            return await self._done(Ask(kind="ask"), RouterStage.pick)
        return await self._ask_model(request, entries)  # rule 5

    async def _ask_model(self, request: RouteRequest, entries: list[Entry]) -> RouterOutcome:
        roster = "\n".join(f"{i}. {e.line}" for i, e in enumerate(entries, start=1))
        parts = Parts(
            input_text="\n".join(
                [
                    "Plants:",
                    fence("roster", "user", roster, FENCE_CAPS["roster"]),
                    "Message:",
                    fence("message", "user", request.text, FENCE_CAPS["chat_message"]),
                ]
            )
        )
        output: RouterOutput | None = None
        try:
            result = await self._gateway.run(
                Route.router, parts, ctx=CallContext(member_id=request.member_id)
            )
            if result.ok and isinstance(result.output, RouterOutput):
                output = result.output
        except AIError:  # outage, a rejected request: the caller offers the roster
            logger.warning("router model call failed; asking the member")
        if output is not None and output.choice == "general":
            return await self._done(General(kind="general"), RouterStage.general)
        number = output.plant_number if output is not None and output.choice == "plant" else None
        if number is not None and 1 <= number <= len(entries):
            plant = entries[number - 1].plant.id
            return await self._done(
                Resolved(
                    kind="resolved", plant_id=plant, stage=RouterStage.model, reply_override=False
                ),
                RouterStage.model,
            )
        return await self._done(Ask(kind="ask"), RouterStage.model)

    async def _done(self, outcome: RouterOutcome, stage: RouterStage) -> RouterOutcome:
        await self._ledger().record_router_stage(stage, self._clock.now())
        return outcome

    async def _roster(self) -> list[Entry]:
        inventory = self._ports.inventory
        rooms = {r.id: r.name for r in await inventory.rooms()}
        entries: list[Entry] = []
        for plant in sorted(await inventory.plants(), key=lambda p: p.id):
            names = [plant.nickname, plant.species_name or "", plant.species_key or ""]
            if plant.species_key is not None:
                profile = await self._ports.species.get(plant.species_key)
                if profile is not None:
                    names += [profile.scientific_name or "", profile.common_name or ""]
            room = "" if plant.placement is None else rooms.get(plant.placement.room_id, "")
            spot = ""
            if plant.placement is not None and plant.placement.spot_distance is not None:
                side = plant.placement.spot_side
                spot = f"{plant.placement.spot_distance.value} {'' if side is None else side.value}".replace(
                    "_", " "
                ).strip()
            species = plant.species_name or plant.species_key or "unknown species"
            fields = (plant.nickname, species, room or "no room", spot or "no spot")
            line = " | ".join(  # one line per plant: a newline in a name must not forge a numbered line
                _cut(" ".join(f.split()), n)
                for f, n in zip(fields, ROSTER_FIELD_CHARS, strict=True)
            )
            if len(line) > ROSTER_LINE_CHARS:
                line = line[: ROSTER_LINE_CHARS - 1] + "…"
            entries.append(
                Entry(
                    plant,
                    frozenset(w for n in names for w in words(n) if w not in STOPWORDS),
                    frozenset(w for w in words(room) if w not in STOPWORDS),
                    line,
                )
            )
        return entries
