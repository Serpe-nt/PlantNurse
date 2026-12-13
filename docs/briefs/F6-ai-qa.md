# F6 — AI QA fixes (QA round 2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/ai-routes.md` Identification rule 3 (Pl@ntNet): agreement needs the hit's score at least MIN_SCORE; Pl@ntNet-only candidates after Claude's, ordered by their own score; the whole Pl@ntNet call bounded at 20 s. Marked "(owner decision 2026-12-13, QA round)".

## You own
`src/plantnurse/ai/**`, `tests/ai/**`.

## Findings to fix
- Q19: "Pl@ntNet agrees" for a 2% hit; Pl@ntNet-only scores ranked against Claude confidences. Probe `/tmp/claude-1000/s/757701967501/scratchpad/qa-ai/p5_merge.py`.
- Q28: a slow Pl@ntNet can hold the identify lock well past 20 s (httpx's timeout is per phase). Bound the whole call (for example `asyncio.timeout`), and count a timeout as a failure (consulted false, logged by type only).

## Acceptance criteria
1. Tests: a 0.02 hit of the same genus leaves the candidate `claude`; a 0.7 hit makes it `both`; a Pl@ntNet-only 0.55 candidate comes after a Claude 0.45 candidate; a Pl@ntNet call that never finishes ends at the bound (use the injected clock or a short patched bound) and the identification still returns Claude's candidates.
2. Existing ai tests and snapshots pass.

## Verification
`make check-scope PKG=ai`.
