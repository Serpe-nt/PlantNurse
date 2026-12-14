# G6 — AI, final QA round (2026-12-13)

Read first: `CLAUDE.md`, then this brief, then the contract sections named below. Contract amendments for this task are marked "(owner decision 2026-12-13)". Finish with the dev report format from `CLAUDE.md`. No git commits. Unit tests never touch the network.

## Contracts
`docs/contracts/ai-routes.md` Identification rule 3: the whole Pl@ntNet call, from waiting for a free slot to the last byte, is bounded at 20 s.

## You own
`src/plantnurse/ai/**`, `tests/ai/**`.

## Finding
W3: in `ai/plantnet.py` the `asyncio.timeout` starts inside `async with self._slots`, so a call queued behind two hung calls can take about 40 s. Put the bound around the slot wait too, and add a test with two hung calls holding the slots (patched short bound).

## Verification
`make check-scope PKG=ai`.
