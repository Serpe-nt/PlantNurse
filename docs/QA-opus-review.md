# PlantNurse plan v1.2 — Opus QA review

2026-12-02 · Six Opus reviewers, each reading the whole package through one lens, read-only. This file is the consolidated, de-duplicated result.

**Status:** all 105 findings were applied on 2026-12-02 in `PLAN.md` version 2.0 and the rewritten briefs. A verification pass by three further Opus reviewers confirmed 98 as fully applied, found 7 only partly applied and 56 new mismatches between briefs, and those were then fixed too. The text below is the review as it stood before the fixes; line references point at version 1.2.

## Summary

| | |
|---|---|
| Raw findings | 117 across six reports |
| After merging duplicates | 105 |
| Blockers | 4 (B1, B2, L1, A1) |
| Major | 57 |
| Minor | 44 |
| Rejected | none |

**How far this was verified.** I checked 14 of the reviewers' quotes against the files, and all were at the cited lines. I judged every finding against the plan's text and kept all of them. I did not re-derive the light reviewer's arithmetic or re-fetch external documentation; the last section lists what the reviewers themselves could not confirm.

Severity: **blocker** = the build stalls or the product is wrong in a way users hit immediately; **major** = real defect, fix before kickoff; **minor** = fix when touching that area.

## 1. Build and orchestration

| ID | Sev | Issue | Fix |
|---|---|---|---|
| B1 | blocker | Wave 0 lists no contract and no fake for protocols that waves 1–4 code against: the engine protocol (`guarded_advice`, `can_complete`, Upcoming, job registry), `CareAdvisor`, light and weather queries, geocoding, the render service. T01 fakes only four contract files, and other devs may not write into `tests/fakes/`. | Add `engine.md`, `care-advisor.md`, `light-weather.md` (with geocoding) and `render.md` to the wave 0 list. T01 fakes every protocol in `docs/contracts/`. Fix T22's pointer to the geocoding contract. |
| B2 | blocker | T22 and T40 cannot finish inside their owned paths. New routers must be registered in `bot/main.py`, new dependencies added in `bot/deps.py`, and the plant card, Home and Today screens changed, but all of those belong to T13 and no later brief owns them. | T13 builds a registration hook (each sub-package exports `register`) and extension points for card actions, Home checklist and Today annotations; or T22 and T40 explicitly co-own the named files. |
| B3 | major | "`make check` must pass for the whole repository" cannot hold while four devs have half-written code in one tree. After wave 2 it also runs `npm run check` with no `node_modules`, and four reviewers run builds concurrently. | Devs and reviewers run a scoped check for their own package. The full check is Lead-only, once per wave. The Makefile installs web dependencies when missing. |
| B4 | major | The wave 0 schema lacks state that later briefs need, and `db/models.py` is Lead-only with no path for mid-wave changes: FSM storage, learned factor and calibration count, evaluation progress, pest and recovery state, notes, growth entries, an "opening window" attribute, router stage counts, each member's active plant, alert markers, the health report. Task origins lack calibration, seasonal advice and photo request. | The Lead walks every brief while writing `domain.md`, adds these, and adds a generic package-state table. Define how the Lead adds migrations between dispatch and review. |
| B5 | major | Shared files are orphaned after wave 0 and are on neither an owned list nor the Lead-only list: `config.py`, `.env.example`, `tests/fakes/**`, `tests/conftest.py`, `events.py`, `clock.py`, package `__init__.py` files. PLAN 4.3 still gives all of `scripts/` to dev-ops. | Extend the Lead-only list; give each brief its package `__init__` and test `conftest`; `config.md` enumerates every variable up front; align PLAN 4.3 with T41. |
| B6 | major | Dependency errors. `can_complete` has two owners (T10 and T30), forming a services↔engine cycle. T33 uses T30 and T34 without listing them. T40 needs T34's watering technique in the same wave. T50 needs T51's ledger queries in the same wave. | One engine function with a guard protocol injected into services. Correct the "Depends on" lists. Move ledger queries into T12 or T31. |
| B7 | major | Several tables have no owning service, so two or three packages would write them directly: nudges, deliveries, the message-to-plant map, decisions, conversations. The router in `ai/` needs a map whose only accessor is in `bot/`. | Add Nudges/Deliveries, MessageMap and Conversations protocols to `services.md` and assign them to T10. |
| B8 | major | Wave 5 runs the end-to-end suite (T42) in parallel with T50 and T51, which own and rewrite all of `bot/` and `ai/`. T42 must make every scenario pass yet may not fix defects it finds. | Run the full suite after T50 and T51 (a wave 6 task), keeping only the harness and the first integration test in wave 5. Allow a scenario to be marked blocked with a linked defect. |
| B9 | major | Four briefs are too large for one dev session: T01 (project, ~40 tables, DTOs, outbox, fakes, logging, alone on the critical path), T30 (11 build items, 22+ criteria), T40 (15 items), T42 (17 scenarios). | Split T01 into foundations and schema-plus-fakes; T30 into scheduler-plus-evaluation and windows-plus-planning; T40 into nudges and chat; T42 as in B8. |
| B10 | major | `app.py` is a substantial composition root (build services, register every subscriber and job, run three loops, shut down cleanly, offline mode) with no specification, no tests, and the Lead "writes no feature code". T42 needs to restart the app with fakes. | An `app.md` contract: each package exports a registration function; `build_app(settings, clock, telegram_transport, ai_client)` with start and stop. T01 builds the tested skeleton. |
| B11 | major | Many product constants are unstated, so the Lead must either invent them silently or stop for the owner repeatedly: claim expiry, chore window widths, snooze options, `initData` freshness, throttle rate, frost margin, heating-season threshold, pest radius, uncertain-delivery timeout, delivery cut-off hour. | A defaults table in PLAN.md, owner-vetoable, plus a rule that the Lead may pick any numeric default and record it. |
| B12 | major | Work that criteria rely on but no task builds: regenerating missing derived images after restore; a renderer for the health-report message; a sender for the spend alert; the admin's "Second opinion" button; "New photo" on the plant card; inputs for "new growth" and "symptom gone". | Assign each to a brief. |
| B13 | minor | Resumability is thin: `STATUS.md` need not record agent IDs, manifests or verdicts; background devs killed by a closed terminal leave half-written files; the Lead's context will compact over seven waves. | Log those per task; define crash recovery; suggest a fresh Lead session per wave started from `STATUS.md`. |
| B14 | minor | Stale headers: T41 and T43 list T42 as a parallel task (it moved to wave 5); T51 omits it. | Correct the three headers. |
| B15 | minor | The suggested permission list is too narrow for four background devs (`npm ci`, `uv add`, `docker build`, `git init`, compound `cd webapp && …`), so prompts will stall waves. | Extend the list; add a Makefile target for the web check. |
| B16 | minor | Three separate sample-data seeds, and demo data is needed in waves 2–3 while the demo seed arrives in wave 5. | One canonical seed in T10; T42 extends it. |
| B17 | minor | `claude.zip` sits in the project root and would be in the first commit, before `.gitignore` exists. | Delete or ignore it before `git init`. |
| B18 | minor | A `CLAUDE_CODE_EFFORT_LEVEL` variable in the shell overrides the effort set in agent files and on the command line. | KICKOFF says to unset it before launching. |
| B19 | minor | T42 and T11 send devs to PLAN.md sections, although devs are told not to read PLAN.md. | Copy the needed lists into the briefs or a contract. |

## 2. Consistency

| ID | Sev | Issue | Fix |
|---|---|---|---|
| X1 | minor | Light verdict bands differ: PLAN lists "too dark, fine, ideal, too bright, scorch risk"; T11 lists "too dark, low, ideal, bright, too bright" plus a scorch flag. | One enum in `domain.md`. |
| X2 | minor | Calibration is "two or three cycles" in PLAN and "three" in T30. | Fix at three. |
| X3 | minor | The window table is assigned to both `care-rules.md` and `nudges.md`. | Keep it in `care-rules.md` only. |
| X4 | minor | `nudges` is "one row per member per message" and `deliveries` is "one per recipient per nudge", which overlap; multi-page rounds have no home for per-page message IDs. | Nudge = logical message; delivery = per recipient; child rows per page. |
| X5 | minor | The soil-check method hint is built twice (T22 in a handler, T34 as a rule). | T34 owns it; T22 calls it. |

## 3. Care rules, nudges and plant health

| ID | Sev | Issue | Fix |
|---|---|---|---|
| C1 | major | The Dry / Moist / Wet reading means the same thing for every species. A stressed fern or calathea must reach "Dry" before watering is allowed, which is too dry for it; a cactus should be dry through the whole pot, not 3 cm down. | Check depth and threshold depend on the species' sensitivity class. |
| C2 | major | The rules assume soil. Intake asks for the growing medium and then ignores it: clay pebbles are permanently "Wet" (veto forever, false drainage risk), water culture has no watering, bark needs soak-and-weigh, and semi-hydro needs nutrients the fertiliser ban forbids. | A task model per medium; non-soil media excluded from the Wet veto, the chronic-wet risk and learning. |
| C3 | major | Watering windows lean the wrong way. Succulents may be watered 2 days early (the harmful direction, and preferred care days use it); moisture-lovers may run late. Fixed day counts ignore interval length. | Drought-tolerant: never early, late by a share of the interval. Moisture-loving: a day early, never late. |
| C4 | major | A watering logged late with an earlier time makes an older Dry reading "current" again, so a critical plant can be watered twice. | A reading counts for a cycle only if it was recorded after that cycle's watering was recorded. |
| C5 | major | Healthy plants have no guard for Moist soil, and the watering sheet's only "not yet" answer is "Still wet", which stores Wet: 24-hour veto, false drainage risk after two cycles, and a daily re-ask. | Separate "Still moist" and "Still wet"; Moist blocks watering for average and drought-tolerant plants; re-date the task from the estimator. |
| C6 | major | A soil reading cannot be undone. A mis-tapped "Wet" on a dry critical plant blocks watering advice for 24 hours; a mis-tapped "Dry" leads straight to watering wet soil. Helpers cannot correct intake mistakes while the admin is away. | Ten-minute undo and admin void for readings; the member who added a plant can edit its facts for a day. |
| C7 | major | Snooze has no limit and can push a must-do item past its latest day indefinitely, with no reminder. Whether escalation counts from the original day, and whether re-evaluation overrides a snooze, is undefined. | Cap snooze by class; none for stressed or critical plants; escalation counts from the original latest day. |
| C8 | major | A critical plant in wet soil is pinged every day although the soil cannot dry that fast. Onboarding a sick collection (first checks, calibration, pest watches, risk fixes) produces messages nearly every day; the nudge-count test covers only a healthy household. | Schedule the next check from the drying forecast; merge same-day pings; an onboarding budget; a test with five critical plants. |
| C9 | major | "Dry" on a critical plant followed by no "Watered" leaves nothing open, so nobody is reminded while the plant sits dry. | A Dry reading that allows watering creates a must-do watering task for today. |
| C10 | major | Undo reopens a task but does not cancel the next occurrence already generated, nor roll back the learned factor. Undo of a bulk action is undefined. | Undo cancels successors and learning; one undo for a whole bulk batch. |
| C11 | major | Nudge planning waits until every plant has a decision, and the fallback covers only AI failure. One plant that errors in code blocks every nudge, including frost alerts. | A failed plant gets a guarded default decision; alerts are exempt from the prerequisite. |
| C12 | major | Members who paused nudges can hide an overdue plant, and the quiet-week note can say "All good" while something is overdue. Which switch controls plant pings is undefined. | Map every nudge kind to a switch; notify the admin when no one is eligible for 48 hours; the note states what is overdue. |
| C13 | major | Pest treatment rounds have no window, so they can ride up to two weeks late. One clean inspection ends the protocol too early; three rounds is wrong for several pests; a one-metre radius misses touching plants in other rooms. | Zero-width windows for treatments; two clean inspections a fortnight apart; rounds and method by pest type. |
| C14 | major | Claims expire silently (leading to double watering), survive removal of the claimant, and are not cancelled by a Wet reading. | Ask the claimant on expiry; removal releases claims; new evidence cancels them. |
| C15 | major | A "Watered" tap usually means the watering already happened, but a stale-revision check refuses it, so the real watering is lost from history. This contradicts "guards limit advice, never records". | Refuse to close the task under old advice, but always offer "I already watered it", which logs the care. |
| C16 | major | The Opus escalation is only partly built: nothing fires a rescue plan when a plant becomes critical, and stressed plants never get the staged plan section 8.6 promises. | A status-change subscriber requests the plan; say where a stressed plant's plan comes from. |
| C17 | major | T34's monthly health-report message is an undeclared nudge with no renderer, and it contradicts "nothing is sent when nothing needs doing". | Keep the report as a screen only, or declare it as an opt-in, admin-only nudge. |
| C18 | minor | "No repotting unless rot or pests" blocks the fix for the plan's own standing risks (no drainage, oversized pot, waterlogged soil). | Allow repotting for those causes. |
| C19 | minor | A status upgrade is suggested on the mere absence of symptoms, can jump from critical to healthy, and the four-week stall rule will fire on dormant plants every winter. | Require positive evidence; one level at a time; a longer stall period in low-light months. |
| C20 | minor | The "pot far too large" risk is in PLAN but not in T34; "dries too fast" cannot be detected once calibration ends. | Add the pot risk; trigger fast-drying from wilting reports or early checks. |
| C21 | minor | Reconciliation matches by kind, so watering a plant leaves its open soil check asking someone to check just-watered soil. Any new diagnosis supersedes unrelated follow-ups. | Watering resolves open soil checks; supersede only follow-ups for the same issue. |
| C22 | minor | Timing conflicts: a test sends a round at 06:00 inside default quiet hours; the delivery cut-off has no number; a late round can be followed minutes later by the evening reminder; whether a planned round waits for the care-round time is unstated. | Validate round time against quiet hours; set the cut-off; skip the reminder after a late round. |
| C23 | minor | "About a week ago" at intake creates a cycle, so a new plant can be told to water with no reading, although 5.4 promises a first soil check. The fertiliser ban also blocks a diagnosed nutrient deficiency. | Every new plant's first action is a soil check; allow half-strength feeding on a deficiency diagnosis. |

## 4. Sun and light model

| ID | Sev | Issue | Fix |
|---|---|---|---|
| L1 | blocker | Light reflected around the room is modelled as a multiplier on the sky light a plant sees directly. It should be a separate, additive term fed by everything entering the room, including the sunbeam on the floor. As written, a spot with no view of the glass gets exactly zero, and spots away from the sill come out roughly 2–10 times too dark, so most plants would read "too dark". | Add a room-average internal reflection term per time step (split-flux method); it fits the table design as one more column. |
| L2 | major | The acceptance test "diffuse light never increases moving back from a window" is false for a plant below the sill: the reviewer computed a 13-fold rise between 2 cm and 50 cm. A correct engine would fail the test. | Restrict the test to plants at or above sill height; add the below-sill case; check the sampler against a closed-form view factor. |
| L3 | major | Species light ranges come from the model as numbers. Published daily-light figures are mostly greenhouse production targets, several times higher than what keeps a houseplant alive indoors, so verdicts skew "too dark". | The model picks a light class; code maps classes to reviewed survival and good-growth thresholds. |
| L4 | major | Judging "light too low" against the current month flags nearly every plant every winter at mid latitudes, with a fix task and a "no adequate spot" message each. | Judge the risk on a growing-season or yearly measure against a survival threshold; in winter only compare spots with each other. |
| L5 | major | Open-Meteo ignores daylight-saving changes inside a request. Fetching three years with `timezone=auto` gives one fixed offset, so about half the hours are an hour off, which shifts the sun by about 15° and breaks east and west windows. | Always request UTC with Unix timestamps. |
| L6 | major | The room's rotation and handedness are never defined, T11 and T23 implement them separately, and the Mini App's screen coordinates run downward. An east–west mirror passes every listed test. | Define the convention with a worked example per wall; a shared test that an east window gets sun only before solar noon. |
| L7 | major | Wall thickness is ignored. In a 30 cm reveal with sun 60° off the window, half a one-metre window is shaded, so beam and scorch risk are overstated. | Add a window depth field (default about 20 cm). |
| L8 | major | The sky is treated as uniformly bright. On clear days much of the diffuse light comes from near the sun, so north rooms are overestimated by up to 2–3 times. | Move the circumsolar share into the beam term. |
| L9 | major | Heatmap and best-spot cost is not budgeted. One table per grid cell means minutes per room per height; the first uncached request would time out. | Evaluate cells as vectors against the archive without tables; background job per room; fixed heights; limit candidates to sills and wall bands. |
| L10 | major | "Direct-sun hours" is undefined (geometric visibility would count overcast hours), and scorch risk keys on hours instead of intensity. | A sun hour needs the beam to reach the plant and DNI ≥ 120 W/m²; scorch combines intensity and a recent step change. |
| L11 | major | Glazing defaults are missing and the factor is ambiguous between visible and solar transmittance (up to 40% apart for low-e glass). Frames and dirt are not modelled. | State visible transmittance; presets per glazing type; a frame fraction and a maintenance factor. |
| L12 | minor | Multiplying an hourly-mean DNI by sub-stepped geometry does not conserve the beam in sunrise and sunset hours. | Start from horizontal beam radiation and renormalise per hour. |
| L13 | minor | A balcony as "a room with one unglazed opening" misses open sides, the slab above and the railing. | Outdoor point with a horizon mask, overhang and railing. |
| L14 | minor | Tolerances are loose (5% outdoor recovery should be under 1%) and none tests the timing of the first and last minute of sun. | Tighten; add a timing test. |
| L15 | minor | Cache keys for tables and profiles omit the model version, so a model fix leaves every verdict stale. | Add model and constants version to the keys. |
| L16 | minor | "Peak intensity" is undefined. | Maximum sub-step value on the verdict plane, used only for scorch. |
| L17 | minor | One light-conversion constant for beam and diffuse underestimates north rooms by 15–25%. | Separate constants. |
| L18 | minor | The weather archive requires a Copernicus acknowledgement that the plan does not show. | Add it to Help. |
| L19 | minor | Cheap omissions worth adding: snow on the ground, sampling several points across a large plant. | Add both. |

## 5. AI layer

| ID | Sev | Issue | Fix |
|---|---|---|---|
| A1 | blocker* | Only block C is frozen for a chat session. The dossier (block B) can change mid-session (a diagnosis, a move, a status change), which rewrites the prompt in front of replayed thinking blocks. On API accounts created after 31 Aug 2026 that is a 400 error; on older ones a silent drop and full cache miss. *Blocker if the account is new. | Snapshot A, B and C on the conversation at session start; deliver changes as appended blocks; or do not replay thinking blocks at all (A13). |
| A2 | major | Cache markers on one-shot routes (decisions, identification, diagnosis, profiles) are written at a premium and almost never read. Heavy reuse really applies only to chat. | A cache policy per route: one system breakpoint on one-shot routes, no dossier marker, no automatic tail. |
| A3 | major | Route-specific instructions have no place in the A–E layout. | System = shared block plus the route's prompt, one breakpoint. |
| A4 | major | "Chat may not contradict the guards" is only a prompt instruction, the answer is streamed before any check, and the guard context sits in the same channel a user could imitate. | Put guard context in system-role messages; a cheap post-check before the answer is finalised. |
| A5 | major | Structured outputs do not support length or range limits. A 141-character reason or a review of 8 days would fail validation and silently drop the plant to the fallback. | Leave limits out of the schema; clamp in code and count it. |
| A6 | major | Refusal fallbacks are rejected by the Batch API, and on Sonnet 5.5 the default fallback does not cover the categories plant topics are most likely to trip (pesticides, toxicity). | Batch routes carry no fallbacks; every route has a non-model refusal path. |
| A7 | major | "Replay exactly as returned" is wrong after a fallback served the turn, and a fallback silently changes the model inside a conversation. A mid-stream refusal leaves partial text on screen. | Replay through a sanitiser; end the session when the serving model changes; discard partial drafts. |
| A8 | major | The cost estimate ignores thinking tokens and omits routes. A steady state of about $10–25 a month is more likely than $5–15, and the bill is dominated by output, which caching does not reduce. | Re-estimate with thinking; measure effort levels before release; collapse re-evaluations close together. |
| A9 | major | `max_tokens`, timeouts and waiting states are unspecified. Thinking counts toward the limit, so large outputs can be cut off into invalid JSON; a high-effort identification can take tens of seconds with no progress shown. | Per-route values, streaming for large outputs, a "working" state for photo routes. |
| A10 | major | Adding a photo to a chat rewrites the cached conversation, and replayed images must be byte-identical or thinking blocks are dropped. | Budget for it; store and resend the exact bytes. |
| A11 | major | The advice reference set cannot measure what it claims: written cases cannot test photo identification, household cases are circular, twenty cases cannot show "zero", and scoring "after guards" tests the code, not the model. | A labelled image set; score before and after guards; deterministic grading; more case types. |
| A12 | major | Species profiles are generated once with no grounding and no real reviewer, and every threshold downstream depends on them. Synonyms (Sansevieria / Dracaena) create duplicate profiles. | Sanity bounds in code; a curated table for common genera; a synonym map; a "looks wrong" action. |
| A13 | minor | Replaying thinking blocks in a tool-less chat costs input tokens and creates most of A1's and A7's risk for little gain. | Replay text-only turns and measure quality. |
| A14 | minor | Tests compare what the assembler built, not what goes on the wire; no expected hit ratio, no alert, no check that the 1-hour entry was written. | Cache diagnostics on chat; a per-turn invariant; expected ratios per route. |
| A15 | minor | Chat at medium effort delays the first token; a 5-minute tail expires between ordinary Telegram replies. | Low effort for chat; longer tail TTL. |
| A16 | minor | The analyses cache key omits effort, system prompt version, schema hash and the model that actually served. | Add them; do not cache fallback or refusal results. |
| A17 | minor | Model-written and user-written text is baked into the dossier and resent on every route, so an injected line persists. | Fence and cap those fields. |
| A18 | minor | The 1568 px image cap is an older limit; pest close-ups may benefit from more, and image tokens are missing from the cost estimate. | Per-route cap. |

## 6. Telegram, Mini App, security and deployment

| ID | Sev | Issue | Fix |
|---|---|---|---|
| T1 | major | Care rounds are paged once at send time, but re-rendering adds "done by…" and claim lines. A full page then cannot be edited, and that copy silently drifts. | Size pages for the longest annotated state; pin items to pages; compact form on failure. |
| T2 | major | The health check does not reflect polling or the scheduler, and plain Docker never restarts an "unhealthy" container. A dead bot can look healthy for days. Signal handling between aiogram and the web server is unspecified. | `app.py` supervises: if any loop ends, exit so the restart policy fires; the health check reads heartbeats; one shutdown path. |
| T3 | major | Nothing prevents two instances. Running `make run` on a laptop with the real token while production runs splits updates and doubles nudges. | A lock file; treat a polling conflict as fatal; `make run` refuses a real token outside dev. |
| T4 | major | How `initData` travels is unspecified. Authenticated thumbnails in image tags would push the full credential into URLs and therefore into Nginx, application and Cloudflare logs. | Header for the API; short-lived signed URLs or blob fetches for images; no query logging. |
| T5 | major | Adding one plant is about 14 steps, so 30 plants is roughly 420 taps plus 30 typed names, followed by a first round of 30 separate soil checks. | Lean intake (photo and room, "same as last"); ask the rest lazily; a per-room soil-walk screen. |
| T6 | major | The single navigation message scrolls out of sight under nudges and chat, so navigation appears to do nothing. Telegram only lets a bot delete messages under 48 hours old, which breaks the stated recovery path. "Persistent bottom row" is ambiguous. | If the screen is not the latest message, send a new one and stub the old; define the bottom row. |
| T7 | major | A per-user throttle will drop the later photos of an album, which arrive as separate updates within milliseconds. | Exempt album parts; throttle text and callbacks only. |
| T8 | major | The room editor: a downward drag closes a Mini App unless vertical swipes are disabled; `initData` expires during a long edit and the save fails; acceptance is desktop-only. | Disable vertical swipes; keep unsaved edits locally; phone-width acceptance; numeric entry as an alternative. |
| T9 | major | There is no way to delete a photo sent by mistake, purge a plant, or remove a former member's chat history, and backups keep everything for 14 days. | Delete photo, purge plant, purge member conversations; say so in Help. |
| T10 | minor | Copying TLS lines from another site can bring an `X-Frame-Options` header that breaks the Mini App in Telegram Web; no Content-Security-Policy; `index.html` has no cache policy. | The site file sets its own headers; `index.html` is not cached. |
| T11 | minor | The redaction filter will not reach uvicorn's, aiogram's or SQLAlchemy's loggers, and nothing forbids logging message text or `initData`. | Configure the root logger; log IDs, never content. |
| T12 | minor | Fanning edits out to every member has no rate-limit handling or coalescing; slow work before answering a button can make the answer fail. | A per-chat render queue; answer the button first. |
| T13 | minor | Outstanding invites cannot be listed or revoked; the code format must fit Telegram's start-parameter rules; a mistyped admin ID locks everyone out of Settings. | Pending invites with Revoke; padding-free codes; the doctor checks the admin ID. |
| T14 | minor | The development login bypass is guarded only by an environment string that `.env.example` might default to. | Default to production; require a loopback peer. |
| T15 | minor | Migrations run on start with no backup first, so rolling back the image leaves old code on a new schema. | Back up before migrating; document rollback as image plus restore. |
| T16 | minor | The slim image has no `sqlite3` command for the backup script; 14 full photo archives sit on the same disk, unencrypted. | Back up from Python; link unchanged photos; off-site step. |
| T17 | minor | A removed member's FSM state, chat session and old messages with live-looking buttons remain. | On removal clear them and stub their messages. |
| T18 | minor | Message length is counted in UTF-16 units; emoji count double, so a page measured at 4,080 can be rejected. | One length function, tested with emoji. |
| T19 | minor | Generated art: a banner is an extra notification per member; the output check cannot see stray lettering; Meta's retention terms are unconfirmed for the photo-portrait option. | Silent banner or none; admin approves assets; portrait stays off until terms are confirmed. |
| T20 | minor | Photos sent as files keep GPS metadata, which would store exact home coordinates despite "city-level only". | Strip metadata on intake. |
| T21 | minor | A reply to a triage diagnosis cannot route to its plant, because that card lives inside the navigation message, which is never mapped. | Send the diagnosis card as its own message and map it. |

## What the reviewers found sound

- Every leftover from earlier designs is gone: group chat, daily digest, "All done", rain as a reading, tilted plane as headline, averaged weather, in-memory events, single-hash photo dedupe.
- Wave order and task ownership within each wave: no two parallel tasks share paths; no wave exceeds four devs.
- The six-case watering guard table, atomic completion, bulk watering re-check, stable task IDs on buttons, late-result handling, recipients re-checked at send.
- Solar geometry conventions, the direct-beam counterexample and the two-date averaging example (both re-computed by the reviewer), the separation into a direct table plus diffuse factors, and the unit conversions for daylight.
- The Claude API request rules in section 9.6, the 512-token cache minimum, TTL ordering, per-route cache families, and starting each new session from dossier plus summary.
- Telegram facts used by the plan: 64-byte callback data, button styles, private-chat-only Mini App buttons, bots editing their own messages without a time limit.
- Agent definitions, launch flags and the subagent-depth variable, checked against Claude Code's documentation.

## Not verified

- The light reviewer's arithmetic (reflection magnitudes, the 13-fold view-factor rise, heatmap timings) was not independently re-computed.
- Whether `parse()` rejects values outside stripped schema limits (A5) is implied by the documentation, not stated.
- Which plant topics actually trigger safety classifiers (A6), real thinking-token volumes (A8), and UTF-16 length counting (T18).
- Docker's behaviour on unhealthy containers and aiogram's signal handling (T2), and the polling conflict error (T3), come from the reviewer's knowledge rather than a document read in this review.
- Whether the `--effort xhigh` launch flag is accepted.
