# I1-services: members choose their language

Track: services (dev-core). Part of the language work. Read `docs/briefs/I1-common.md` first: it holds the two-stage method and the rules that apply to this brief.

## You own
- `src/plantnurse/services/**`
- `tests/services/**`

## Read
`CLAUDE.md`, `docs/briefs/I1-common.md`, `docs/contracts/i18n.md` (all of it), `docs/contracts/services.md` (Users, rule 8 and the role matrix).

## Do
1. `Users.set_language(actor, language)`: sets the acting member's own language. Admin or helper only; the system actor and strangers get `PermissionDenied`. Event `member_updated` when it changed, none when it did not. One transaction with its event (outbox).
2. Every `Member` the services package returns carries `language` from the `users.language` column (migration `0004` adds it with default `en`).
3. The services package composes almost no member-visible text (error codes only). Stage 1 and 2 of the common brief apply only if you find member-visible English; list what you found.

## Baseline
Before you start (2026-12-16, after the Chief's foundation), your package's suite fails only where the foundation added something for you to implement. Existing tests allowed to change: none. Check yourself before you report: `git diff --numstat -- tests webapp` lists every test file you changed; a line count in the second column is a deleted or edited line.

## Acceptance
- `UsersConformance` (`tests/contracts/services.py`, new test `test_language_is_english_until_the_member_sets_their_own`) passes against the real implementation.
- A test that a member's language survives a restart of the services (read back from the database).
- `make check-scope PKG=services` passes.
