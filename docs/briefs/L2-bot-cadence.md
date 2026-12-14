# L2 — Bot: cadence questions, chores on the card and in Edit (QA round 3, 2026-12-14)

Read /home/vaka/projects/plantnurse/CLAUDE.md first (rules for dev agents, report format). Several dev agents work at the same time in other packages: stay strictly inside the paths you own, run ruff format only on your own paths (never `ruff format src` or `tests` as a whole), and do not run `make check`. Port every scenario named below into a regression test in the repository (it must fail before your change and pass after). Never read secrets.

## Contracts
- `docs/contracts/care-rules.md` §7 rule 11 **Lapse** (cadence question text and the card line).
- `docs/contracts/engine.md` §1 rule 13 (`Engine.chore_cadences`, `Engine.set_chore_cadence`).
- `docs/contracts/nudges.md` `CareMessageContent.cadence_questions` and §7 rule 9.
- The domain types exist (`ChoreCadence`, `CadenceQuestion`) and `FakeEngine` has both methods (storage and validation). The real engine is being built at the same time by another agent: code against the protocol and the fake.

## You own
`src/plantnurse/bot/**`, `tests/bot/**`.

## Build
1. **Care message**: render each `cadence_questions` entry after the room walk as one line, "<Chore> (<plant nickname>) was left 3 times. Keep it, do it half as often, or stop it for this plant?", with buttons Keep / Half as often / Stop for this plant. A tap answers the callback first, calls `set_chore_cadence` (Keep = `normal`), and redraws that page with a short confirmation in place of the buttons ("Rotate (Pothos): half as often."). A repeat or stale tap changes nothing and says so. Callback data within 64 bytes; all text through the escape helper; paging (UTF-16 lengths) still holds with questions present.
2. **Plant card**: when `chore_cadences` is not empty, one line "Chores changed: rotate stopped, clean leaves half as often" (chore names as the bot already words them).
3. **Edit → Chores**: a button shown only when the plant has a changed chore; the screen lists each changed chore with "Back to normal" (`set_chore_cadence(..., normal)`); Back returns to Edit.
4. A refused call (PermissionDenied, NotFound for an archived plant, ValidationFailed) shows a plain line, never an error.

## Acceptance
Tests for each item, including a page with two cadence questions, a stale tap, and the snapshot screens that change (say which). `make check-scope PKG=bot`.
