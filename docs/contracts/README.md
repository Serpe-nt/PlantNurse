# Contracts

The shared truth for data shapes, protocols and rules. Only the Chief Lead changes these files. A change is announced under "Contract changes" in `docs/status/chief.md` and updates the fakes and conformance suites in the same commit.

**A contract wins over a brief.** Where a brief and a contract differ, follow the contract and name the difference in your report under "Deviations".

## Files

| File | Holds | Code home (built in the foundation, Chief-only afterwards) |
|---|---|---|
| `domain.md` | IDs, enums, `CHORE_KINDS`, the Actor, errors, presets and `obstruction_profile`, limits, every table with its owner and columns, where state lives and every `package_state` key, canonical JSON | `plantnurse.domain.ids`, `.enums`, `.actor`, `.errors`, `.presets`, `.limits`, `.tables`, `.canonical`; `plantnurse.db.models.*`; `plantnurse.db.types` |
| `services.md` | Users, Household, Inventory, Care, Health, Notes, Tasks, Photos, MessageMap with their entity DTOs; `TASK_RESPONSES`; the Actor rule; the role matrix; the household loader for tests (`tests/fakes/household.py`) | `plantnurse.domain.services` |
| `events.md` | Outbox events, their payloads and the subscriber rule | `plantnurse.events` (machinery), `plantnurse.domain.events` (one model per event) |
| `care-rules.md` | The settled care rules: readings, cycle, guards, windows, care days, tasks, health rules, media | rules only; numbers in `plantnurse.config.DEFAULTS` or the owning package's constants module |
| `engine.md` | Engine, CareGuard, DecisionStore, JobRunner; GuardedAdvice, windows, Upcoming, Attention, evaluation state; `guard_action`; the `CareWindowsPart` seam; the engine's jobs | `plantnurse.domain.engine` (`JobRunner` defined in `plantnurse.container`, re-exported) |
| `care-advisor.md` | CareAdvisor: standing risks, light advice, recovery, pests, technique, check wording, monthly report | `plantnurse.domain.care_advisor` |
| `light-weather.md` | Room frame and its frame helpers, Weather, Light, their DTOs; the weather package's jobs and events | `plantnurse.domain.light_weather` |
| `ai-routes.md` | Routes and wire rules; PlantIntelligence, SpeciesKnowledge, DecisionAdvisor, PhotoComparison, Chat, Router, LedgerQueries; the probe and the reference replay | `plantnurse.domain.ai`; `plantnurse.ai.probe` (T12), `plantnurse.ai.reference` (T51) |
| `nudges.md` | Nudge kinds and content, NudgeStore, NudgeSink, UrgentAlerts, AdminNotices, the release job and delivery states | `plantnurse.domain.nudges` |
| `render.md` | Render and `RENDER_SIZES` | `plantnurse.domain.render` |
| `art.md` | ArtLibrary and the art key grammar | `plantnurse.domain.art` |
| `bot-framework.md` | BotExtensions, BotRegistry, BotDrain; sub-package registration, named slots, callback and start-payload rules, what the bot stores where; the recording transport for tests (`tests/fakes/telegram.py`) | `plantnurse.domain.bot_framework` |
| `web-api.md` | Mini App endpoints, authentication, headers | — (the web package `plantnurse.web`; no domain module) |
| `app.md` | `register(container)`, the container, FSM storage, package state, the job registry and every job, `JobOutcome`, tick loop, `build_app`, supervisor, health, backup, migration status, logging, dev fault hook, data directory and container image, the Clock | `plantnurse.container`, `.app`, `.supervisor`, `.health`, `.state`, `.logging`, `.clock`, `.__main__`; `plantnurse.db.backup`, `plantnurse.db.migrate` |
| `config.md` | Environment variables and `Settings`, household settings, capability flags, `DEFAULTS`, dependencies | `plantnurse.config` |
| `fixtures/` | `room_frame_east_west.json`: the shared east/west room-frame fixture (`light-weather.md` §2.13) | read in place by tests; never copied |

## Conventions

- **Protocol headings.** Every protocol is introduced by a level-2 heading written exactly `## Protocol: <Name>`. Tests parse these headings. Its fake is `Fake<Name>` in `tests/fakes/<module>.py` and its suite is `<Name>Conformance` in `tests/contracts/<module>.py`, where `<module>` is the contract file name with `-` turned into `_` (`care-advisor.md` gives `care_advisor`, `light-weather.md` gives `light_weather`, `ai-routes.md` gives `ai_routes`, `bot-framework.md` gives `bot_framework`). The foundation types in `app.md` (`Container`, `StateHandle`, `JobRegistry`, `Clock`) have no such section and no `Fake<Name>`; the clock's test double is `ManualClock` (`app.md` §12). One exception to the suite name: `Engine` has two suites, `EngineGuardsConformance` and `EngineWindowsConformance` (`engine.md` §6).
- **Not protocols.** Arrange hooks for the suites (`<Name>Arrange`), internal seams (`CareWindowsPart`) and test helpers (the recording transport, the household loader, `FakeClaudeClient`) are described under numbered or `###` headings, never `## Protocol:`. They get no `Fake<Name>` and no suite of their own.
- **Python signatures are normative.** The code blocks under a protocol are what `plantnurse.domain.*` declares as a `typing.Protocol`. Every method is `async` unless the block shows it without `async`. Implementations may add keyword-only parameters with defaults, never change the given ones.
- **DTOs** are frozen pydantic v2 models (`model_config = ConfigDict(frozen=True)`). Lists in DTOs are tuples. Field order as written.
- **Aware datetimes.** Every `datetime` written in a DTO code block is implemented as `pydantic.AwareDatetime`, so a naive value is refused at the boundary.
- **Time.** Instants are aware UTC `datetime`s. Household-local calendar days are `datetime.date`, always in the household time zone (`Household.time_zone()`). Local clock times are `datetime.time`. Nobody calls `datetime.now()`; take the injected `Clock`.
- **IDs** are `int` NewTypes from `plantnurse.domain.ids`, except `BatchId`, `SpeciesKey`, `AssetKey` and `OperationId` (strings; `OperationId` is an `Annotated` type that validates its pattern).
- **Errors** are the typed errors in `domain.md`. A protocol method raises only the errors its contract names, plus `PermissionDenied` and `NotFound` wherever it takes an `Actor` or an ID.
- **Owner-only SQL.** Only the owning package reads or writes its tables (`domain.md`). Everyone else uses the owner's protocol, resolved with `container.get(Protocol)`.
- **Starting values** (numbers the plan marks `*` or that a dev chose) are marked `# starting value` in the constants module that holds them.
