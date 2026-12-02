# T02d Domain protocols III: AI routes, bot framework

Agent: dev-ai. Runs last of the three follow-ups, after T02c and T02b (it imports their modules).

## Goal

Turn the protocols, DTOs, constants and pure helpers of `ai-routes.md`, `bot-framework.md` into typed Python in `plantnurse.domain`, exactly as the contracts write them, so the fakes (T03, T04) and every track import one shared definition.

## You own

- `src/plantnurse/domain/ai.py`
- `src/plantnurse/domain/bot_framework.py`
- `tests/domain/ai_bot/**` (with an empty `__init__.py`).

Read only: everything T01 and T02 built (`src/plantnurse/domain/ids.py`, `enums.py`, `actor.py`, `errors.py`, `presets.py`, `limits.py`, `canonical.py`, `tables.py`, `src/plantnurse/events.py`, `container.py`, `clock.py`, `config.py`). If you need a change there, put it under "Requests".

## Read first

`CLAUDE.md`, `docs/contracts/README.md` (the conventions: protocol headings, normative signatures, frozen DTOs, tuples, time, IDs), `domain.md`, then `docs/contracts/ai-routes.md`, `docs/contracts/bot-framework.md` in full.

## Build

1. One module per contract (`<module>` = the contract file name with `-` turned into `_`). Every `## Protocol: <Name>` becomes a `typing.Protocol` class `<Name>` with exactly the methods, parameters, defaults and return types the contract's code block shows; methods are `async` unless shown without. Do not add methods.
2. Every DTO in the contract's code blocks becomes a frozen pydantic v2 model (`model_config = ConfigDict(frozen=True)`), fields in the order written, lists as tuples, unions as written. Discriminated unions use the field the contract names.
3. Enums: import shared ones from `plantnurse.domain.enums`. Value sets the contract keeps local (Literal types, local enums) live in your module.
4. Constants and pure helpers that the contract places in your module: implement them exactly, with docstrings citing the contract section.
5. Imports go one way: your modules may import `plantnurse.domain.{ids,enums,actor,errors,presets,limits,canonical}`, `plantnurse.events` and `plantnurse.container`, and the domain modules of other contracts when the contract says a type comes from there. No import of any feature package (`plantnurse.services`, `engine`, `ai`, ...). No I/O.
6. `domain/ai.py`: every protocol and DTO of `ai-routes.md` (PlantIntelligence, SpeciesKnowledge, DecisionAdvisor, PhotoComparison, Chat, Router, LedgerQueries and their DTOs, the route output models of §9, `RouteSpec` and the route table if the contract places them in `plantnurse.domain.ai`). Structured-output models carry no length or range limits in their JSON schema (clamping happens in code).
7. `domain/bot_framework.py`: the protocols, DTOs, slot entry types and the pure functions `max_callback_bytes` and `max_screen_callback_bytes` as `bot-framework.md` writes them.

## Acceptance criteria

- `make check-scope PKG=domain` passes (ruff, mypy, tests).
- A test parses each of your contract files: for every `## Protocol: <Name>` heading there is a `typing.Protocol` class `<Name>` in the matching module, and the set of its method names equals the set of `def` names in the contract's code block for that protocol.
- A test checks that every class defined in your contracts' Python code blocks (DTOs) exists in the matching module and is frozen (assigning a field raises).
- Round trip: for at least three DTOs per module (including one union), `Model.model_validate_json(m.model_dump_json()) == m`.
- A test shows the JSON schema of every route output model in `ai-routes.md` §9 has no `maxLength`, `minLength`, `maximum`, `minimum`, `maxItems` or `minItems`.
- `max_callback_bytes` is tested against the 64-byte limit with the worst cases `bot-framework.md` names.

## Out of scope

Implementations of the protocols (the tracks build them), fakes and conformance suites (T03, T04), database models (T02).
