# T02c Domain protocols II: light and weather, render, art

Agent: dev-sun. Runs right after T02, first of the three follow-ups (T02c, then T02b, then T02d), because the others import its module.

## Goal

Turn the protocols, DTOs, constants and pure helpers of `light-weather.md`, `render.md`, `art.md` into typed Python in `plantnurse.domain`, exactly as the contracts write them, so the fakes (T03, T04) and every track import one shared definition.

## You own

- `src/plantnurse/domain/light_weather.py`
- `src/plantnurse/domain/render.py`
- `src/plantnurse/domain/art.py`
- `tests/domain/light/**` (with an empty `__init__.py`).

Read only: everything T01 and T02 built (`src/plantnurse/domain/ids.py`, `enums.py`, `actor.py`, `errors.py`, `presets.py`, `limits.py`, `canonical.py`, `tables.py`, `src/plantnurse/events.py`, `container.py`, `clock.py`, `config.py`). If you need a change there, put it under "Requests".

## Read first

`CLAUDE.md`, `docs/contracts/README.md` (the conventions: protocol headings, normative signatures, frozen DTOs, tuples, time, IDs), `domain.md`, then `docs/contracts/light-weather.md`, `docs/contracts/render.md`, `docs/contracts/art.md` in full.

## Build

1. One module per contract (`<module>` = the contract file name with `-` turned into `_`). Every `## Protocol: <Name>` becomes a `typing.Protocol` class `<Name>` with exactly the methods, parameters, defaults and return types the contract's code block shows; methods are `async` unless shown without. Do not add methods.
2. Every DTO in the contract's code blocks becomes a frozen pydantic v2 model (`model_config = ConfigDict(frozen=True)`), fields in the order written, lists as tuples, unions as written. Discriminated unions use the field the contract names.
3. Enums: import shared ones from `plantnurse.domain.enums`. Value sets the contract keeps local (Literal types, local enums) live in your module.
4. Constants and pure helpers that the contract places in your module: implement them exactly, with docstrings citing the contract section.
5. Imports go one way: your modules may import `plantnurse.domain.{ids,enums,actor,errors,presets,limits,canonical}`, `plantnurse.events` and `plantnurse.container`, and the domain modules of other contracts when the contract says a type comes from there. No import of any feature package (`plantnurse.services`, `engine`, `ai`, ...). No I/O.
6. `domain/light_weather.py` holds the room-frame helpers of `light-weather.md` §2 as real, deterministic implementations (`wall_azimuth`, `compass8`, `wall_length`, `outward_normal`, `right_when_facing`, `room_to_enu`, `enu_to_room`, `vector_azimuth`, `sun_vector_room`, `window_span`, `room_to_screen`, `screen_to_room`, `validate_room_geometry`, `validate_position`, `light_band`, `fallback_dark_months` and any other helper the contract lists there), with the fixed reason codes of §2.11. They use only the standard library and NumPy.
7. `render.py` and `art.py`: protocols, DTOs, constants (`RENDER_SIZES`, `UI_ASSETS`, the key grammar and `asset_kind`, and the rest the contracts place in `plantnurse.domain`).

## Acceptance criteria

- `make check-scope PKG=domain` passes (ruff, mypy, tests).
- A test parses each of your contract files: for every `## Protocol: <Name>` heading there is a `typing.Protocol` class `<Name>` in the matching module, and the set of its method names equals the set of `def` names in the contract's code block for that protocol.
- A test checks that every class defined in your contracts' Python code blocks (DTOs) exists in the matching module and is frozen (assigning a field raises).
- Round trip: for at least three DTOs per module (including one union), `Model.model_validate_json(m.model_dump_json()) == m`.
- The frame helpers reproduce every geometric value in `docs/contracts/fixtures/room_frame_east_west.json` that does not depend on a sun-position library, within the fixture's tolerances; round trips room → ENU → room and room → screen → room return the input within 1 mm at rotations 0, 90, 137 and 359 (hypothesis).
- `validate_room_geometry` and `validate_position` raise `ValidationFailed` with each §2.11 code in a table-driven test.
- `asset_kind` accepts every key form of `art.md` and rejects malformed keys.

## Out of scope

Implementations of the protocols (the tracks build them), fakes and conformance suites (T03, T04), database models (T02).
