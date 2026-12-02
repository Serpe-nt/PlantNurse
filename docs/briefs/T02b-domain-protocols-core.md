# T02b Domain protocols I: services, engine, events, nudges, care advisor

Agent: dev-core. Runs after T02c (it imports `plantnurse.domain.light_weather`); T02d runs after it.

## Goal

Turn the protocols, DTOs, constants and pure helpers of `services.md`, `events.md`, `engine.md`, `nudges.md`, `care-advisor.md`, `care-rules.md` into typed Python in `plantnurse.domain`, exactly as the contracts write them, so the fakes (T03, T04) and every track import one shared definition.

## You own

- `src/plantnurse/domain/services.py`
- `src/plantnurse/domain/engine.py`
- `src/plantnurse/domain/events.py`
- `src/plantnurse/domain/nudges.py`
- `src/plantnurse/domain/care_advisor.py`
- `tests/domain/core/**` (with an empty `__init__.py`).

Read only: everything T01 and T02 built (`src/plantnurse/domain/ids.py`, `enums.py`, `actor.py`, `errors.py`, `presets.py`, `limits.py`, `canonical.py`, `tables.py`, `src/plantnurse/events.py`, `container.py`, `clock.py`, `config.py`). If you need a change there, put it under "Requests".

## Read first

`CLAUDE.md`, `docs/contracts/README.md` (the conventions: protocol headings, normative signatures, frozen DTOs, tuples, time, IDs), `domain.md`, then `docs/contracts/services.md`, `docs/contracts/events.md`, `docs/contracts/engine.md`, `docs/contracts/nudges.md`, `docs/contracts/care-advisor.md`, `docs/contracts/care-rules.md` in full.

## Build

1. One module per contract (`<module>` = the contract file name with `-` turned into `_`). Every `## Protocol: <Name>` becomes a `typing.Protocol` class `<Name>` with exactly the methods, parameters, defaults and return types the contract's code block shows; methods are `async` unless shown without. Do not add methods.
2. Every DTO in the contract's code blocks becomes a frozen pydantic v2 model (`model_config = ConfigDict(frozen=True)`), fields in the order written, lists as tuples, unions as written. Discriminated unions use the field the contract names.
3. Enums: import shared ones from `plantnurse.domain.enums`. Value sets the contract keeps local (Literal types, local enums) live in your module.
4. Constants and pure helpers that the contract places in your module: implement them exactly, with docstrings citing the contract section.
5. Imports go one way: your modules may import `plantnurse.domain.{ids,enums,actor,errors,presets,limits,canonical}`, `plantnurse.events` and `plantnurse.container`, and the domain modules of other contracts when the contract says a type comes from there. No import of any feature package (`plantnurse.services`, `engine`, `ai`, ...). No I/O.
6. `domain/events.py`: one frozen model per event in `events.md` §2, subclassing `plantnurse.events.Event`, with `event_type` equal to the event name and the payload fields listed in the table (types from `plantnurse.domain`), registered with T01's type registry so the dispatcher can rebuild them.
7. `domain/services.py`: `TASK_RESPONSES` equal to `care-rules.md` §8 and the `ServicesBundle` dataclass as `services.md` writes it. `domain/engine.py` re-exports `JobRunner` from `plantnurse.container`.

## Acceptance criteria

- `make check-scope PKG=domain` passes (ruff, mypy, tests).
- A test parses each of your contract files: for every `## Protocol: <Name>` heading there is a `typing.Protocol` class `<Name>` in the matching module, and the set of its method names equals the set of `def` names in the contract's code block for that protocol.
- A test checks that every class defined in your contracts' Python code blocks (DTOs) exists in the matching module and is frozen (assigning a field raises).
- Round trip: for at least three DTOs per module (including one union), `Model.model_validate_json(m.model_dump_json()) == m`.
- A test parses the event tables of `events.md` §2: every event name has exactly one class with that `event_type`, and its payload field names equal the listed ones (plus `event_id` and `occurred_at`).
- A test shows `TASK_RESPONSES` covers every `TaskKind` and equals the `care-rules.md` §8 table.

## Out of scope

Implementations of the protocols (the tracks build them), fakes and conformance suites (T03, T04), database models (T02).
