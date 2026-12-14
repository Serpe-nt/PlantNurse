# L1 — Engine: lapse, cadence questions and chore cadence (QA round 3, 2026-12-14)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Several dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Port every scenario named below into a regression test in the repository (it must fail before your change and pass after). Never read secrets.

## Contracts (read these first)
- `docs/contracts/care-rules.md` §7 rule 11 **Lapse** (new).
- `docs/contracts/engine.md` Engine protocol (two new methods) and §1 rule 13 **Chore cadence** (new); the Spring wake-up sentence.
- `docs/contracts/nudges.md` `CadenceQuestion`, `CareMessageContent.cadence_questions`, §7 rule 9 (new).
- The Chief already added the domain types (`ChoreCadence` in `domain/enums.py`, `CadenceQuestion` and the content field in `domain/nudges.py`, the protocol methods on `Engine` and `CareWindowsPart` in `domain/engine.py`) and a minimal `FakeEngine.chore_cadences` / `set_chore_cadence` (storage and validation only).

## You own
`src/plantnurse/engine/**`, `tests/engine/**`, `tests/fakes/engine.py`, `tests/contracts/engine.py` (delegated for this task), and `tests/e2e/**` assertions that encode the old behaviour (list each one you change). Not `care/**`: if care code undoes a lapse (for example re-dates a lapsed risk fix or re-creates a withdrawn risk photo), list the exact problem under Requests.

## Build
1. **Lapse** (care-rules §7 rule 11) in nudge planning: count each open item's ignored rounds from released care messages (distinct local dates on or after its current `earliest_on`); at 3, lapse it as the rule says (chores re-dated to the window for today + interval with `reset_original`; intake questions superseded so `ensure_intake`'s gap applies; risk fixes re-dated 30 days later; risk photos superseded), and leave it out of the message being planned. Never for waterings, checks, reservoir items, water changes, flushes, episode photos, follow-ups, rescue checkpoints or pest-protocol items. Lapsed items and cadence questions never make a care day by themselves; Upcoming must agree.
2. **Cadence question**: the first lapse of a plant's chore kind (no `cadence_asked:<plant>:<kind>` yet) records a pending question; the care message planned then, or the next one, carries it in `cadence_questions`; once a released care message carried it, it is marked asked. Constants with one-line notes (3 rounds, 30 days for risk fixes).
3. **`chore_cadences` / `set_chore_cadence`** on the real engine (via the care-windows part), as engine.md §1 rule 13 says, honoured by chore recurrence (half = double interval; stopped = supersede open one, create none, spring round included; back to normal = created like a first chore). Make the fake follow the same effects and add conformance cases (permission, NotFound, not_a_chore, stopped supersedes and creates none, half doubles the next interval, normal resumes).
4. Leftovers: a conformance case for snooze before the window opens (add a snooze hook to the arrange protocol in `tests/contracts/engine.py` and both arrange classes); Upcoming should not list more intake questions on a care day than the care message would carry (2); a spring-round test with `Weather.dark_months()` provided (not the fallback).

## Acceptance
- A fast planner-level walk test (no 10-minute probe): one plant with ignored chores, an ignored intake question on each of 4 plants, a risk fix and a risk photo, over 40 days: each lapses after 3 messages; messages carry at most the open non-lapsed items; one cadence question per plant and kind; intake questions rotate (each plant's question is shown within the walk); the risk fix returns 30 days later.
- `make check-scope PKG=engine` and `uv run pytest -q -n 4 tests/contracts tests/e2e/care_nudges` pass. Report what the walk test prints.
