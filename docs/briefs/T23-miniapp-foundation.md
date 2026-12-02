# T23 — Mini App backend and shell

Track: web-ops · Agent: dev-web · Order: 1 · Needs merged: foundation · Builds against fakes of: services

## Goal

The base every Mini App screen stands on: a web package registered into the application, a truthful health check, header-only authentication, a development bypass that cannot reach production, safe headers, rate limits, asset retention across releases, the base endpoints, and a frontend shell and API client that feel native in Telegram. Later tasks (T24 room editor, T33 screens) add endpoints and screens by adding files, never by editing yours.

## You own

Backend:
- `src/plantnurse/web/__init__.py`, `web/app_routes.py`, `web/auth.py`, `web/dev_bypass.py`, `web/health.py`, `web/headers.py`, `web/rate_limit.py`, `web/assets.py`, `web/errors.py`, `web/deps.py`
- `src/plantnurse/web/api/__init__.py`, `web/api/me.py`, `web/api/household.py`, `web/api/photos.py`
- `tests/web/conftest.py`, `tests/web/test_registration.py`, `tests/web/test_health.py`, `tests/web/test_auth.py`, `tests/web/test_dev_bypass.py`, `tests/web/test_headers.py`, `tests/web/test_rate_limit.py`, `tests/web/test_assets.py`, `tests/web/test_logging.py`, `tests/web/test_base_api.py`

Frontend:
- `webapp/package.json`, `webapp/package-lock.json`, `webapp/tsconfig.json`, `webapp/vite.config.ts`, `webapp/vitest.config.ts`, `webapp/index.html`
- `webapp/src/main.tsx`, `webapp/src/routes.ts`, `webapp/src/shell/**`, `webapp/src/api/**`, `webapp/src/ui/**`, `webapp/src/screens/home/**`

Nothing else. Not `app.py`, `config.py`, `.env.example`, the Makefile, `pyproject.toml`, `tests/fakes/**` or `tests/contracts/**`. The web package owns no database tables; it reaches everything through the protocols in the contracts. A setting, dependency or protocol change you need goes under "Requests" in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/app.md`: `register(container)`, the heartbeat accessor, offline mode.
- `docs/contracts/web-api.md`: endpoints and the authentication header.
- `docs/contracts/services.md`: Users, Household and Photos protocols, the `Actor` rule and the role matrix.
- `docs/contracts/config.md`: `ENV`, the bot token, the public URL, the bypass setting, `initData` freshness and the Mini App limits.
- `https://core.telegram.org/bots/webapps` for `initData` validation, theme parameters, safe areas, BackButton, MainButton and HapticFeedback.

## Build

### Backend (FastAPI, `web/`)

1. **Registration.** `web/__init__.py` exposes `register(container)` as `app.md` describes. It adds routers, middleware and static serving to the application the container builds; it never starts a server. Paths: the built frontend under `/app/`, the API under `/api/`, and `/healthz`.
   - **Router discovery,** so later tasks add files instead of editing yours: `web/api/__init__.py` imports every module in `web/api/` that defines a module-level `router` (an `APIRouter`) and includes them in sorted module-name order. A module without `router` is skipped.

2. **Health.** `GET /healthz` reads the heartbeats through the accessor in `app.md`. It returns 200 only when the last successful `getUpdates` is under two minutes old, the last scheduler tick is under two minutes old, and the database answers a trivial query; otherwise 503. In offline mode (`TELEGRAM_OFFLINE=1`) the polling part reports `offline` and does not turn the check red; the scheduler and database rules still apply. The body is JSON with each component's state (`ok`, `stale`, `offline`, `error`) and age in seconds, and nothing else: no secrets, versions or configuration values. No authentication; `no-store`.

3. **Authentication.** One FastAPI dependency used by every `/api/` route.
   - The credential is Telegram `initData`, accepted **only** from the header `Authorization: tma <initData>`. `initData` in a query parameter, cookie or body is ignored and the request is refused as unauthenticated. The server never sets a cookie.
   - Validation on every request, no session cache: parse the URL-encoded string; build the data-check string from every received field except `hash`, as `key=value` lines sorted by key and joined by a line feed; `secret_key = HMAC-SHA-256(key = "WebAppData", message = bot token)`; expected hash = hex of `HMAC-SHA-256(key = secret_key, message = data-check string)`; compare with `hmac.compare_digest`. Refuse with 401 when `hash` is missing or wrong, when `auth_date` is missing or unparsable, older than 24 hours (freshness from settings, default 24 h), or more than 5 minutes in the future. Use the injected clock, never `datetime.now()`.
   - Then membership and role: resolve the Telegram user ID through the Users protocol into an `Actor` on every request. A non-member, or a member removed since the app was opened, gets 403. Roles are enforced by the services through the `Actor`; routers pass it on and add no rules.
   - Never log `initData`, its hash or the `Authorization` header. Log the user ID and route only.

4. **Development bypass.** A setting (named in `config.md`) that admits a fixed sample member without `initData`. It works only when all three hold: `ENV=dev`; the ASGI peer (`scope["client"]`) is `127.0.0.1` or `::1`; and the raw request headers contain none of `X-Forwarded-For`, `X-Real-IP`, `Forwarded`, `CF-Connecting-IP` (check raw headers, because proxy-header middleware can rewrite the peer). With the bypass enabled and `ENV` anything other than `dev`, `register` raises and the application does not start. `.env.example` defaults to `ENV=production`; you do not edit it.

5. **Security headers** on every response the web package produces:
   - `Content-Security-Policy: default-src 'self'; script-src 'self' https://telegram.org; style-src 'self'; img-src 'self' blob: data:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors https://web.telegram.org`. Scripts come only from the app and `https://telegram.org/js/telegram-web-app.js`. Set inline styles only through the DOM style API (Preact's `style` object does this); if you need `'unsafe-inline'` for styles, say so in the report.
   - `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
   - **No** `X-Frame-Options`: it would stop Telegram Web from framing the app.
   - Cache policy: `/app/` and `/app/index.html` `Cache-Control: no-store`; hashed files under `/app/assets/` `Cache-Control: public, max-age=31536000, immutable`; every `/api/` response and `/healthz` `Cache-Control: no-store`.

6. **Asset retention.** On registration, copy the image's built `/app/assets/` files into `/data/webapp/assets/` and write a manifest for this release (release ID = hash of the sorted asset list). Keep files named in the previous release's manifest; delete files that belong to neither the current nor the previous release. Serve `/app/assets/` from the data volume, so a phone still holding the old `index.html` can load its assets after an upgrade.

7. **Rate limits** (in-process, per member after authentication): 30 requests per 10 s, of which at most 5 writes (POST, PUT, PATCH, DELETE) per 10 s; failed authentications across all callers at most 30 per minute. Values from settings in `config.md`; if absent, use these as constants and request them. Over a limit: 429 with `Retry-After`.

8. **Base endpoints** from `web-api.md`: current user and role (`me.py`); household summary for Home (`household.py`); photo thumbnail and full image by photo ID through the Photos protocol (`photos.py`), served with the authentication header like every other route, `no-store`, the correct image content type. Pydantic models at the boundary.

### Frontend (Vite, strict TypeScript, Preact; no UI kit)

9. **Shell.** Load `https://telegram.org/js/telegram-web-app.js` before the app bundle. Call `ready()` and `expand()`. Theme from Telegram's theme variables in light and dark, updated live on `themeChanged`; safe-area and content-safe-area insets (`safeAreaChanged`, `contentSafeAreaChanged`); BackButton tied to router history; a MainButton helper; HapticFeedback helpers; a helper to disable and re-enable vertical swipes (`disableVerticalSwipes`, Bot API 7.7+, skipped when absent) for screens that drag. Shared UI pieces (sheet, number field, list row, loading, empty and error states) live in `webapp/src/ui/`.

10. **Routing.** `webapp/src/routes.ts` collects every `webapp/src/screens/*/route.ts` with `import.meta.glob(..., { eager: true })`; each exports a path pattern and a component. Later tasks add a folder, never edit `routes.ts`. The router ignores Telegram's launch parameters (any `tgWebApp…` fragment or query), and the app never sends `location.href` or its fragment to the server or a log. Deep links: `start_param` values `room_<id>` and `plant_<id>` (present when opened by a `startapp` link) map to `/rooms/<id>` and `/plants/<id>`; `web_app` buttons on a plant card or room view carry no `start_param` and open those paths directly.

11. **API client** (`webapp/src/api/`). Every request carries `Authorization: tma <Telegram.WebApp.initData>`. Nothing credential-like goes into a URL. `loadImage(photoId)` fetches with the header and returns a `URL.createObjectURL` blob URL; a hook revokes it when the image leaves the screen. Errors: 401 shows "This session has expired. Close the app and open it again from the chat." and leaves any caller state intact (T24 keeps unsaved edits); 403 shows "You are no longer a member of this household."; 409 returns the server's current state to the caller; 429 waits for `Retry-After` and retries once.

12. **Home screen** (`screens/home/`): summary cards from the household summary, links to Rooms and (when present) the dashboard, with loading, empty and error states in both themes.

13. `npm run check` in `webapp/package.json` runs type-check, vitest and build. `make check-web` calls it; you do not edit the Makefile.

## Acceptance criteria

- `register(container)` mounts `/app/`, `/api/` and `/healthz`; a test builds the app with fakes through `build_app` and reaches all three. A test module dropped into `web/api/` with a `router` is included; one without is skipped.
- Health with an injected clock: green when both heartbeats are 119 s old and the database answers; 503 when the polling heartbeat is 121 s old, when the scheduler heartbeat is 121 s old, and when the database query fails; in offline mode a missing polling heartbeat reports `offline` and stays green.
- Authentication: valid `initData` in the header accepted; tampered field, tampered hash, missing hash, `auth_date` 24 h + 1 s old, and `auth_date` 6 minutes ahead all 401; a non-member 403; the same valid `initData` in a query parameter or cookie is refused; the comparison goes through `hmac.compare_digest` (patched and asserted). A member removed after one request is refused on the next.
- Bypass: works with `ENV=dev` from `127.0.0.1` with no forwarding headers; refused from a non-loopback peer; refused from loopback with `X-Forwarded-For`; refused with `ENV=production`; `register` raises when the bypass is enabled and `ENV` is not `dev`.
- Headers: every `/api/` response and `/healthz` carry `Cache-Control: no-store`; `index.html` carries `no-store`; a hashed asset carries `immutable`; every response carries the CSP above and `nosniff`; no response carries `X-Frame-Options`.
- Asset retention: after registering release 2 over release 1, a release-1 asset still serves; after release 3 it is gone; the manifest is written deterministically (sorted).
- Logging: records captured during authenticated requests contain no `initData`, hash or `Authorization` value.
- Rate limits: the 31st request in 10 s from one member, and the 6th write, get 429 with `Retry-After`; another member is unaffected; the 31st failed authentication in a minute gets 429.
- Photo endpoint: returns bytes only with a valid header; a URL with credentials is never generated.
- Vitest: the client sends the header and never puts `initData` in a URL; `loadImage` returns a `blob:` URL and revokes it; 401, 403, 409 and 429 handling; `start_param` mapping; the router ignores `tgWebApp…` parameters; route discovery picks up a new `screens/*/route.ts`; the theme follows `themeChanged`; the swipe helper calls `disableVerticalSwipes` when present and is a no-op when absent.
- Manual check, stated in the report: the shell and Home in a desktop browser in `dev` mode with sample data, in both themes and at 360 px width.
- `make check-scope PKG=web` and `make check-web` pass. Report the gzipped bundle size; target under 200 KB for the finished app, so report this task's share.

## Out of scope

The room editor, room and window endpoints and the Rooms list (T24). Dashboard, plant detail, sun chart, heatmap, timeline and care logging (T33). Docker, Nginx and Cloudflare (T41). Uvicorn, proxy-header and signal configuration (`app.py`, the Chief).
