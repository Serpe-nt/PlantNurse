# light-006: live tests are blocked by the autouse network fixture

Track: light · Filed: 2026-12-04 · Affects: every track with live tests (light T43, ai T12/T51) · Blocking: no

## What is needed

`tests/conftest.py`'s autouse fixture `_no_network` calls `socket_allow_hosts(LOOPBACK)` for every test, including tests marked `live` run with `--run-live`. `enable_socket()` does not lift a host allow-list, so a live test cannot reach its API. Proposed fix, in `_no_network`: skip the restriction when `request.node.get_closest_marker("live")` is set and `--run-live` was given.

## Why

Found when the owner ran `tests/art/test_live.py --run-live` on 2026-12-04: `SocketConnectBlockedError` on the first request, nothing sent. `tests/ai/live/` has the same problem and has not been run yet.

## Workaround in use

`tests/art/test_live.py` overrides `_no_network` by name at module level for its own test. Other live tests need the same until this is fixed.

## Decision (Chief)

Chief, 2026-12-04. **Accepted.** `tests/conftest.py` `_no_network` skips the loopback allow-list for a test marked `live` when `--run-live` is given; every other test stays blocked, also under `--run-live`. Checked both ways with a throwaway test (a plain test's connect is blocked, a live test's is not). Commit d0a821f. The per-track overrides (`tests/art/test_live.py`, `tests/ai/live/conftest.py`) are no longer needed and may be removed.
