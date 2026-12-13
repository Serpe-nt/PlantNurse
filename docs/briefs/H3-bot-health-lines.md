# H3 — Bot: amount note and shared-cause lines, photo wording, Diagnose after "Worse" (owner decision 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
- `docs/contracts/care-advisor.md` §2.3 (`RoomPattern`, `room_patterns`), §3 (`Technique.amount_note`), §6 rules 5 and 5a (photo texts), §2.2 rule 10 (the `outgrown_pot` texts reach the card through `StandingRisk.explanation` and `fix`; no label map is needed).
- `docs/ACCEPTANCE.md` items 7.12, 7.13, 7.15, 7.16.

## You own
- `src/plantnurse/bot/**`, `tests/bot/**` (snapshots included).

## Acceptance criteria
1. Plant card: when `CareAdvisor.technique_for(plant_id).amount_note` is not None, one line with that text, placed with the watering or pot lines; no line otherwise.
2. Plant card: when the plant is in a `RoomPattern` (`room_patterns(room_id)` for the plant's current room), one line "🏠 " + the pattern's text.
3. Today screen: one line per pattern from `room_patterns()`: "🏠 <room name> (<nicknames, comma-separated, in plant_id order>): <text>". Nothing when there is none. No message is sent for a pattern.
4. Care message: the photo-request item no longer says "weekly"; it reads "photo, same angle as last time." (Help text that says weekly photos is corrected the same way.)
5. Photo-request result: a "Worse" comparison offers a "🩺 Diagnose" button that opens the existing diagnosis flow for that plant (reuse the entry the plant card uses), next to the existing buttons.
6. Tests for each item, with the fakes: room patterns through `FakeCareAdvisor.arranged_patterns` (a list of `RoomPattern`); an amount note by patching the fake's `technique_for` in the test to return a `Technique` with `amount_note` set (the fake computes none yet). Snapshots updated only where these changes show. `tests/fakes/**`, `tests/contracts/**` and `domain/**` are Chief-only: list any need under Requests.

## Verification
`make check-scope PKG=bot`.
