# Conformance suites

A suite is a class named `<Protocol>Conformance` in `tests/contracts/<module>.py`. It has no `Test` prefix, so
pytest never collects it by itself. A package runs it by subclassing it in its own tests folder and giving it a
`subject` fixture. The fake of the protocol passes every suite already (`tests/contracts/test_fakes_core.py`);
a real implementation must pass the same one.

## The recipe

```python
import pytest

from plantnurse.domain.engine import Engine
from tests.contracts.engine import EngineGuardsConformance
from tests.contracts.subject import Subject
from tests.fakes.plugin_core import FakeWorld


class TestMyEngineGuards(EngineGuardsConformance):
    @pytest.fixture
    def subject(self, fake_services: FakeWorld) -> Subject[Engine]:
        w = fake_services
        return Subject(impl=w.engine, clock=w.clock, arrange=w.engine_arrange)
```

For a real implementation, build `impl` (and the other protocols it needs) from your package, on a migrated
temporary SQLite file (`migrated_db`) and the `manual_clock` fixture, and pass an `arrange` that creates
prerequisites through the implementation's own protocols. Never reach into another package's tables.

## What a subject is

`Subject(impl, clock, arrange)` (`tests/contracts/subject.py`): `impl` is the protocol under test, `clock` the
`ManualClock` it reads (starts at 2026-12-01 06:00 Europe/Berlin, 05:00 UTC), `arrange` the hooks below.

| Suite module | Suites | Arrange protocol |
|---|---|---|
| `engine` | `EngineGuardsConformance`, `EngineWindowsConformance`, `CareGuardConformance`, `DecisionStoreConformance`, `JobRunnerConformance` | `EngineArrange` (`plant`, `reading`, `watering`), `CompletionArrange` (adds `occurrence`, `resolve`), `DecisionStoreArrange`, `JobRunnerArrange` |
| `services` | `UsersConformance`, `HouseholdConformance`, `InventoryConformance`, `PhotosConformance`, `MessageMapConformance`, `CareConformance`, `HealthConformance`, `NotesConformance`, `TasksConformance` | `ServicesArrange`: the wired bundle, the canonical household's IDs, an admin and a helper actor, `events(type)` |
| `nudges` | `NudgeStoreConformance`, `UrgentAlertsConformance`, `AdminNoticesConformance`, `NudgeSinkConformance` | `NudgeArrange` |
| `care_advisor` | `CareAdvisorConformance` | `CareAdvisorArrange` (care-advisor.md section 12) |

The services and nudge suites run on the canonical household (`load_household`, `tests/fakes/household.py`):
two members (Alex admin, Anna helper), three rooms, twelve plants. The fixture `canonical_household` loads it
into `fake_services` and returns its IDs by key.

## Fixtures (loaded by `tests/conftest.py` as a plugin)

| Fixture | Gives |
|---|---|
| `manual_clock` | a `ManualClock` at 2026-12-01 06:00 Europe/Berlin |
| `migrated_db` | `Settings` of a temporary data directory with the SQLite file upgraded to head |
| `fake_services` | a `FakeWorld`: every core fake on one shared store, the clock and the arrange hooks |
| `canonical_household` | the canonical household loaded into `fake_services`; its `HouseholdIds` |

## Rules

- Tests never touch the network. Only loopback (127.0.0.1, ::1) and Unix sockets are allowed.
- Fakes and factories use no randomness and read no wall clock: IDs count up, instants come from the clock.
- A test adds records through the protocols or the arrange hooks, never by SQL.
- A suite asserts the contract only. Where a contract is silent, the suite is too.
