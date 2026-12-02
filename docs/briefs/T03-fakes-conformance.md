# T03 — Fakes and conformance suites I

Track: foundation · Agent: dev-core · Order: 3 (together with T04) · Needs merged: T02 · Builds against fakes of: —

## Goal

What the tracks need to build against the household's core before it exists: an in-memory fake for every protocol in `services.md`, `engine.md`, `nudges.md` and `care-advisor.md`; a conformance suite per protocol that the fake passes today and the real implementation must pass later; factories; one canonical sample household that every later task and the demo seed reuse; and the shared test configuration. T04 runs at the same time and does the same for light and weather, AI routes, render, art and the bot framework, plus the Telegram transport and the Claude client. After the foundation these files are Chief-only. A fake that is wrong here misleads a whole track, so fakes follow their contracts exactly, including the settled care rules.

If this proves too large for one session, the Chief Lead may split it at this line: T03a is the services fakes and suites (`tests/fakes/services.py`, `tests/contracts/services.py`); T03b is the engine, nudges and care-advisor fakes and suites, the factories, the household, `plugin_core.py`, `subject.py`, the README and `tests/conftest.py`.

## You own

- `tests/conftest.py`.
- `tests/fakes/__init__.py`, `tests/fakes/services.py`, `tests/fakes/engine.py`, `tests/fakes/nudges.py`, `tests/fakes/care_advisor.py`, `tests/fakes/factories.py`, `tests/fakes/household.py`, `tests/fakes/plugin_core.py`.
- `tests/contracts/__init__.py`, `tests/contracts/subject.py`, `tests/contracts/README.md`, `tests/contracts/services.py`, `tests/contracts/engine.py`, `tests/contracts/nudges.py`, `tests/contracts/care_advisor.py`, `tests/contracts/test_fakes_core.py`.
- `tests/meta_core/**` (tests of your own helpers).

You own exactly the files listed above, including the shared package files `tests/fakes/__init__.py` and `tests/contracts/__init__.py`, which stay empty apart from a docstring. Every file in `tests/fakes/` and `tests/contracts/` not listed above belongs to T04: do not create or edit it. T04 imports your `tests/contracts/subject.py`, so write that file first, exactly as given in Build 2.

## Read first

`docs/contracts/domain.md`, `services.md`, `events.md`, `care-rules.md`, `engine.md`, `nudges.md`, `care-advisor.md`, `app.md`, `config.md`. Read only: `src/plantnurse/container.py`, `app.py`, `clock.py`, `state.py`, `src/plantnurse/domain/**`.

## Build

### 1. Fakes

- One in-memory class per protocol in your four contract files, in the module named after the contract: Users, Household, Inventory, Care, Health, Notes, Tasks, Photos (including the stored copy for a given size) and MessageMap in `services.py`; the engine protocol with `guarded_advice`, `can_complete`, the guard protocol injected into services, `window_for`, `snooze_limit`, `next_check_in_days`, Upcoming, evaluation state and the decision store in `engine.py`; NudgeStore and NudgeSink, with the urgent-alert and admin-notice entry points, in `nudges.py`; CareAdvisor in `care_advisor.py`. If one of these contracts names a protocol not in this list, fake it too. The job registry is not an engine protocol: it lives on the container (T01), so it gets no fake here.
- Each fake implements its protocol fully: mypy accepts it where the protocol is expected, and it behaves as the contract says. Fakes that share data share one in-memory store, so a watering logged through `FakeCare` resolves the open task in `FakeTasks`, and `FakeEngine` sees it.
- Every fake takes a clock; none calls `datetime.now()`. Each exposes test controls in its docstring: scripted answers, injected failures ("raise on the next call", "unavailable"), and a call log.
- Fakes emit the events `events.md` lists for the changes they make (member removed, purge requested, claim expired and the others) to an in-memory event log a test can read.
- **Rules the fakes enforce** (tracks build on their behaviour; `care-rules.md` is authoritative):
  - Roles: helpers may view, log care, answer and claim tasks, add photos; only the admin changes inventory, rooms, settings, members and status overrides; strangers can do nothing; the system actor may create and update task occurrences and store decisions, but never logs care or a reading. Violations raise the typed permission error.
  - Both times (happened-at, recorded-at), origin and member on every care entry and reading. A last watering reported at intake is an approximate care entry with origin `intake`: it seeds the estimator and starts no care cycle.
  - A watering logged in the app starts a care cycle. A reading belongs to the cycle only if it both happened and was recorded after the cycle's watering. The current reading is the latest non-voided reading in the cycle; for a plant with no cycle yet, it is the plant's latest non-voided reading.
  - Guards: stressed, critical, new (no cycle) and calibrating plants may be advised to water only with a current ready reading at most 24 h old, otherwise "check first"; healthy plants past calibration may be advised without a reading, but a not-ready reading in the last 24 h blocks it; a wet reading (or a "fine" reservoir) in the last 24 h blocks it for every plant; never within 12 h of a logged watering.
  - A ready reading that makes watering allowed opens a must-do watering occurrence for today. Otherwise watering and check occurrences come only from decisions.
  - Logged care is always accepted, resolves the matching open occurrence, and a logged watering also resolves any open check for that plant.
  - Completion writes exactly one care entry, together with the occurrence. Undo within 10 minutes by the same person or the admin applies to care entries, readings and bulk batches: it voids, reopens the occurrence with its original window, cancels any successor created from the undone completion; a second undo does nothing. The admin can void at any time.
  - Snooze moves the same occurrence and never past its latest day plus the allowance (drought-tolerant 3 days, average 1, moisture-loving none); it is refused for stressed or critical plants, follow-ups and treatments.
  - A claim records no care, expires after 2 hours (emitting claim expired), and is cancelled by a not-ready reading or the claimant's removal.
  - The care-state revision increases on every care entry, reading, void and task resolution, and on nothing else.
  - Windows from `window_for`: drought-tolerant healthy watering never early, late by the larger of 3 days or 20% of the interval; average 1 day early to 1 day late; moisture-loving 1 day early, never late; waterings and checks for a stressed or critical plant the due day only (this row wins; their chores keep ordinary windows); follow-up, rescue checkpoint and pest treatment round the due day or one day late; reservoir check and water change 1 day early to 1 day late; chores rotate ±7, clean leaves ±7, feed −3/+7, pest check ±5, repot check ±14, intake question +14.
  - `next_check_in_days` after a not-ready or wet reading is at least 1 (the fake may return a scripted value, default 2).

### 2. Conformance suites

- `tests/contracts/subject.py` holds exactly this, and T04 relies on it:

  ```python
  from dataclasses import dataclass
  from typing import Any, Generic, TypeVar
  from plantnurse.clock import ManualClock

  T = TypeVar("T")

  @dataclass(frozen=True)
  class Subject(Generic[T]):
      impl: T            # the implementation under test
      clock: ManualClock # the clock it uses
      arrange: Any       # creates prerequisites through the implementation's own protocols
  ```

- One suite per protocol: a base class whose name does not start with `Test` (`UsersConformance`), so pytest does not collect it on its own. It requests one fixture, `subject`, returning a `Subject`.
- Each suite tests what the contract states, through the protocol only: every method's normal path, every documented error, and every rule above that applies to it. Never internals.
- `tests/contracts/test_fakes_core.py` subclasses each of your suites with a `subject` built on the fakes.
- The engine suite includes the seven-case table for a critical soil plant (all within an hour unless stated):

  | Events in order | "Water" allowed? |
  |---|---|
  | Ready reading | Yes |
  | Ready reading, then Watered | No: new cycle, no reading yet |
  | Ready, then not-ready | No: the latest reading wins |
  | Ready, then wet | No |
  | Wet, then ready | No: wet veto |
  | No reading | No |
  | Ready reading at 12:30, then a watering entered at 21:00 dated 08:00 | No: the reading does not belong to that cycle |

  and `can_complete` returning each of: fine; already resolved (naming who); advice changed (with the evidence).
- **How a later task runs a suite against its real code.** Put this recipe at the top of `tests/contracts/README.md`, with a working example against a fake in `tests/meta_core/`:

  ```python
  # tests/services/test_users_conformance.py
  import pytest
  from tests.contracts.services import UsersConformance
  from tests.contracts.subject import Subject

  class TestRealUsers(UsersConformance):
      @pytest.fixture
      def subject(self, migrated_db, manual_clock):
          impl = ...      # build the real implementation on migrated_db
          return Subject(impl=impl, clock=manual_clock, arrange=...)
  ```

### 3. Factories (`tests/fakes/factories.py`)

Builders for DTOs and for records created through the service protocols: `member`, `room`, `window`, `plant` (medium, class, status, indoor or outdoor), `care_event`, `reading`, `occurrence`, `decision`, `nudge`. Defaults are fixed values, never random, never the current time. Factories for species profiles and weather hours are T04's.

### 4. The canonical sample household (`tests/fakes/household.py`)

One deterministic household that every later task and the demo seed reuse: plain data, `CANONICAL_HOUSEHOLD`, plus `load_household(services, actor)`, which creates it through any implementation of the service protocols (fake or real) and returns a lookup from stable keys (`"monstera"`, `"living_room"`) to the created IDs. Loading it twice into the same services is refused, not duplicated.

- **Location:** Berlin (52.52 N, 13.405 E, 34 m, `Europe/Berlin`).
- **Members:** admin "Alex" (Telegram user 100001) and helper "Anna" (100002).
- **Rooms and windows.** A room's rotation is the compass azimuth of its +y axis; walls are named by outward normal: A = rotation, B = rotation + 90°, C = rotation + 180°, D = rotation + 270°.
  - `living_room`: 5.0 × 4.0 m, height 2.6 m, rotation 0°, light walls. A 1.6 × 1.5 m double-glazed window on wall C (south), sill 0.8 m; a 1.0 × 1.5 m double-glazed window on wall B (east), sill 0.8 m, opens for airing. Both have glazed fraction 0.75 (the share of the opening that is glass) and reveal depth 0.2 m.
  - `bedroom`: 3.5 × 3.5 m, height 2.6 m, rotation 0°, medium walls. A 1.2 × 1.4 m low-e double window on wall A (north), sill 0.9 m, glazed fraction 0.75, reveal depth 0.2 m, with an obstruction profile (building opposite, 20° high).
  - `balcony`: outdoor, facing west (rotation 270°), the building behind it to the east as the horizon mask, a slab above at 2.5 m, a glass railing 1.0 m high (preset transmittance 0.8).
- **Plants (12):**

  | Key | Name | Room | Medium | Class | Status | Notes |
  |---|---|---|---|---|---|---|
  | `monstera` | Monstera deliciosa | living room | soil | average | healthy | |
  | `sansevieria` | Dracaena trifasciata (Sansevieria) | living room | soil | drought-tolerant | healthy | synonym case |
  | `orchid` | Phalaenopsis | living room | bark | moisture-loving | healthy | on the south sill |
  | `pothos_reservoir` | Epipremnum aureum | living room | clay pebbles with reservoir | average | healthy | |
  | `calathea` | Goeppertia (Calathea) | living room | soil | moisture-loving | critical | pot with no drainage hole |
  | `fern` | Nephrolepis exaltata | bedroom | soil | moisture-loving | stressed | shelf at 1.2 m |
  | `aloe` | Aloe vera | bedroom | soil | drought-tolerant | healthy | pot far too large |
  | `tradescantia_water` | Tradescantia zebrina | bedroom | water culture | average | healthy | |
  | `unknown_plant` | "Plant 9" | bedroom | unknown | unknown | healthy | species, medium and last watering unknown; new to the home |
  | `basil` | Ocimum basilicum | balcony | soil | moisture-loving | healthy | outdoor, rain-exposed |
  | `rosemary` | Salvia rosmarinus | balcony | soil | drought-tolerant | healthy | outdoor, rain-exposed |
  | `pelargonium` | Pelargonium | balcony | soil | average | stressed | outdoor, under the slab, not rain-exposed |

- Positions and heights are fixed numbers in the data. No care history is included (T53's demo seed adds it). A helper `seed_cycles(services, plant_key, n, interval_days, end)` adds `n` completed watering cycles, each with a ready reading before the watering, so a test can put a plant past calibration.

### 5. Shared test configuration

- `tests/conftest.py`:
  - Blocks the network for every test with pytest-socket: all inet sockets refused; Unix-domain sockets allowed (asyncio's event loop needs a socket pair).
  - `live` tests are skipped unless `--run-live` is given.
  - Loads `tests.fakes.plugin_core` as a plugin, and `tests.fakes.plugin_edges` only if that module exists (T04 writes it; check with `importlib.util.find_spec`, so the suite runs while T04 is unfinished).
- `tests/fakes/plugin_core.py` provides the fixtures `manual_clock` (a `ManualClock` at 2026-12-01 06:00 Europe/Berlin, held in UTC), `migrated_db` (a temporary SQLite file upgraded to head), `fake_services` (all your fakes on one shared store), and `canonical_household` (loaded into `fake_services`).

## Acceptance criteria

- Your checks cover only your own files, because T04 writes in the same folders at the same time: ruff and mypy pass on every file in your "You own" list (run them on those paths explicitly, not on whole folders), `make check-scope PKG=meta_core` passes, and `pytest tests/contracts/test_fakes_core.py tests/meta_core` passes.
- A test in `tests/meta_core/` reads the protocol headings in `services.md`, `engine.md`, `nudges.md` and `care-advisor.md` and fails if any protocol lacks a fake or a suite.
- mypy accepts each fake where its protocol is expected (one typed assignment per fake).
- The engine suite's seven cases and `can_complete`'s three outcomes pass against the fake engine.
- The services suites cover, against the fakes: the role matrix for every mutating method × admin, helper, stranger and system actor; the system actor refused for a watering and a reading; an intake-reported watering is approximate, has origin `intake` and starts no cycle; with no cycle, the current reading is the latest non-voided reading; one care entry per completion; a ready reading on a critical plant opens one must-do watering for today; a logged watering resolves the open check; undo voids, reopens with the original window, cancels the successor, and a second undo does nothing; a reading undone within 10 minutes is voided and refused after; snooze moves the same occurrence and refuses to pass its limit, and is refused for the critical plant; a claim records no care, expires after 2 hours with a claim-expired event, and is cancelled by a not-ready reading.
- The window suite checks each row of the window table, including that a stressed plant's watering has a zero-width window while its rotation keeps ±7 days.
- `tests/contracts/README.md` shows the recipe, and `tests/meta_core/` runs exactly that recipe against a fake.
- `load_household` creates exactly 2 members, 3 rooms, 3 windows and 12 plants through the fakes; a second call is refused; the data contains every growing medium, at least one plant of each status, an outdoor rain-exposed plant and an outdoor sheltered one. `seed_cycles(…, "monstera", 3, 7, …)` leaves the monstera past calibration.
- A test opening a TCP connection to 127.0.0.1 fails under the default configuration; the conftest loads without `plugin_edges` present.
- No fake, factory or household value depends on the current time or on randomness: two runs produce identical data.

## Out of scope

Everything T04 owns: light and weather, AI routes, render, art and bot-framework fakes and suites, the recording Telegram transport, the fake Claude client, their fixtures and factories. Real implementations. Recorded Open-Meteo fixtures and the end-to-end harness (T42). History, photos and the demo seed (T53). If a contract is ambiguous, implement the reading you think right and list it under "Requests".
