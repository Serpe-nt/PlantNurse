# ai track status

Track Lead: ai. Worktree `../plantnurse-ai`, branch `track/ai`. Owns `src/plantnurse/ai/` and its tests, `scripts/ai_report.py`, the evaluation scripts.

Order: T12 → T21 → T25 → T31 and T36 together → T51.

## Tasks

| Task | Dev agent ID | Dispatched (UTC) | Report received | Review | Ready to merge | Commit |
|---|---|---|---|---|---|---|
| T12 AI gateway, cache policy, ledger | ace11228d142b8f9a (dev-ai) | 2026-12-03T12:41:57Z | 2026-12-03T12:59Z; fixes 13:09Z, 13:15Z | PASS (round 3) | **yes** | aabe826 |

## T12

- Started from `main` at bdda381 (merge: already up to date).
- Review: round 1 FAIL (criterion 10 untested; criterion 19 hard-coded timeouts; `usage.iterations` entry without a model priced as unknown; non-AI exceptions could escape `run`; refusal/fallback never parsed by the real SDK). Round 2 FAIL (transport and malformed-body exceptions escaped `run`/`stream`; one test file name outside owned paths). Round 3 PASS.
- Scoped check at commit: `make check-scope PKG=ai` exit 0, 240 passed, 4 live deselected; ledger-query conformance suite 9 passed against the real `SqlLedgerQueries`.
- Decision: criterion 19's "one constants block" is read as the modules `ai-routes.md` names (`routes.py`, `clamp.py`, `ledger_queries.py`); each starting value is marked there.
- Decision: fence caps follow `ai-routes.md` §3 rule 3 (nickname and room 40), not the brief's 60; the contract is the shared truth.
- Manifest (54 files): `src/plantnurse/ai/` — `__init__.py`, `register.py`, `wiring/__init__.py`, `gateway.py`, `routes.py`, `layout.py`, `fence.py`, `dateguard.py`, `clamp.py`, `structured.py`, `errors.py`, `ledger.py`, `ledger_queries.py`, `pricing.py`, `fake_client.py`, `probe.py`, `prompts/shared_v1.md`; `tests/ai/` — `__init__.py`, `conftest.py`, `stubs/__init__.py`, `snapshots/wire_<route>.json` (12), `test_gateway_routes.py`, `test_gateway_calls.py`, `test_gateway_batch.py`, `test_gateway_register.py`, `test_gateway_escapes.py`, `test_layout.py`, `test_fence.py`, `test_fence_untrusted_input.py`, `test_dateguard.py`, `test_clamp.py`, `test_structured.py`, `test_ledger.py`, `test_ledger_pricing.py`, `test_ledger_queries.py`, `test_wire_snapshots.py`, `test_wire_responses.py`, `test_wire_failures.py`, `test_conformance_ledger.py`, `test_probe.py`, `live/__init__.py`, `live/conftest.py`, `live/test_gateway_live.py`.
- Integrated against: shared `FakeClaudeClient` (tests/fakes) for gateway behaviour; real `AsyncAnthropic` over a mock transport (`ai/fake_client.py`) for wire snapshots and SSE; real `SqlLedgerQueries` on migrated SQLite against `LedgerQueriesConformance`. No other protocols used.
- Starting values chosen (dev): concurrency 4; batch retrieve timeout 60 s, batch results 120 s, count tokens 60 s; SDK max retries 2; `daily_decision` effort low; timeouts (s) identify 120, species_profile 300, diagnose 120, rescue_plan 300, daily_decision 90, chat and general_chat 180, guard_check 60, router 30, summarise 60, photo_compare 120, weekly_review 120; expected minimum cache-read ratios chat and general_chat 0.6, daily_decision 0.3, weekly_review and photo_compare 0.2, flagged only at 20+ calls a month; fence caps as `ai-routes.md` §3 rule 3 (nickname and room 40, not the brief's 60; the contract wins).

- Live tests written, not run (need the owner's approval and key): two one-shot calls with a cache read on the second (about $0.02); chat two turns, 1 h write then read (about $0.02); count tokens of A alone, at least 512 (free); mid-conversation system message with fallbacks on (about $0.01).
- Follow-ups for later ai tasks:
  - `Gateway.count_tokens` and `submit_batch` let a caller bug (unknown route, `None` parts) escape as `KeyError`/`AttributeError`; wrap the early build as `_flow` does (T36 uses batch; T51 hardening at the latest).
  - A fallback to `claude-sonnet-5` may reject a request carrying G (mid-conversation system message); the route's non-model path covers it. Confirm in T51's live pack.
  - A ledger write failure is logged and swallowed (`ai_call_id=None`); an abandoned stream writes no row; the semaphore slot is held while a stream is consumed; the fence truncation counter is process-global; date-guard month names are case-sensitive.
  - Wire tests build the client with `max_retries=0` but the gateway uses `with_options(max_retries=2)`; a new wire test on a 5xx would sleep through retries.

## Requests

| File | Need | Workaround |
|---|---|---|
| `docs/requests/ai-001.md` | Settings fields for per-route model and effort overrides (at least `daily_decision` effort) | `routes.with_overrides` exists; defaults from the brief are used |
| `docs/requests/ai-003.md` | `AiErrorKind` values `transport` and `malformed_response` | kind `unavailable`, detail in the row's `diagnostics` |
| `docs/requests/ai-002.md` | Shared fake Claude client: raw-body capture, `diagnostics`, ordered batch results | `ai/fake_client.py` wire fake over a mock transport |

Checked and not needed: `ai/prompts/*.md` already ships in the wheel (hatchling includes it; verified with `uv build --wheel`).
