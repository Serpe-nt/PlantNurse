"""In-transaction lifecycle hooks.

T10 owns plants, members and photos; T14 owns the care, reading, health, note and task rows that
hang off them. T14 registers async hooks here; T10 calls them inside the same transaction as the
change, so a hook that raises rolls the whole change back. With no hook registered the operation
still works. The registry is provided on the container (`container.get(LifecycleHooks)`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from typing import Protocol

from plantnurse.domain.actor import Actor
from plantnurse.domain.enums import FactState, LazyFact
from plantnurse.domain.ids import MemberId, OccurrenceId, PlantId
from plantnurse.services.common.uow import Tx

# Archive: cancel the plant's open and snoozed occurrences as the system; return their IDs.
type PlantArchivedHook = Callable[[Tx, PlantId], Awaitable[Sequence[OccurrenceId]]]
# Purge: delete care, reading, health, note and task rows. Runs before the plant row is deleted.
type PlantPurgedHook = Callable[[Tx, PlantId], Awaitable[None]]
# Removal: release the claims the member holds; return the occurrence IDs released.
type MemberRemovedHook = Callable[[Tx, MemberId], Awaitable[Sequence[OccurrenceId]]]


@dataclass(frozen=True)
class IntakeAnswer:
    """One Inventory call that answers lazy facts (services.md Inventory rule 9)."""

    actor: Actor
    plant_id: PlantId
    facts: tuple[LazyFact, ...]  # the facts this call answers, in intake order
    state: FactState  # the state each fact was given
    occurrence_id: OccurrenceId | None  # the intake_question the caller names, if any


class IntakeHooks(Protocol):
    """T14's side of "answering an intake question"; the occurrences are its rows."""

    async def matches(
        self, tx: Tx, plant_id: PlantId, facts: Collection[LazyFact], occurrence_id: OccurrenceId
    ) -> bool:
        """True only when the occurrence is an open intake_question of that plant asking for that
        fact. Inventory calls it once per fact the call touches, with a one-element `facts`, and
        a helper who is not the adder may edit only when every call returns true. Never raises."""
        ...

    async def answer(self, tx: Tx, answer: IntakeAnswer) -> tuple[OccurrenceId, ...]:
        """Resolve the intake question(s) the call answers and return their IDs.

        With `occurrence_id`: it must be an open intake_question of the plant whose fact is among
        `facts`; one no longer open raises Conflict("occurrence_not_open", current=...), any other
        ValidationFailed("occurrence_id", "not_for_fact"); it is resolved as done, response
        `answered`, resolved_via task, record `fact:<name>`. Without it: the plant's open
        intake_question for each answered fact, if there is one, is resolved the same way."""
        ...


class LifecycleHooks:
    def __init__(self) -> None:
        self._archived: list[PlantArchivedHook] = []
        self._purged: list[PlantPurgedHook] = []
        self._removed: list[MemberRemovedHook] = []
        self.intake: IntakeHooks | None = None

    def on_plant_archived(self, hook: PlantArchivedHook) -> None:
        self._archived.append(hook)

    def on_plant_purged(self, hook: PlantPurgedHook) -> None:
        self._purged.append(hook)

    def on_member_removed(self, hook: MemberRemovedHook) -> None:
        self._removed.append(hook)

    def set_intake(self, hooks: IntakeHooks) -> None:
        self.intake = hooks

    async def run_plant_archived(self, tx: Tx, plant_id: PlantId) -> tuple[OccurrenceId, ...]:
        ids: set[OccurrenceId] = set()
        for hook in self._archived:
            ids.update(await hook(tx, plant_id))
        return tuple(sorted(ids))

    async def run_plant_purged(self, tx: Tx, plant_id: PlantId) -> None:
        for hook in self._purged:
            await hook(tx, plant_id)

    async def run_member_removed(self, tx: Tx, member_id: MemberId) -> tuple[OccurrenceId, ...]:
        ids: set[OccurrenceId] = set()
        for hook in self._removed:
            ids.update(await hook(tx, member_id))
        return tuple(sorted(ids))
