# T34 — Plant-health rules: standing risks, light advice, recovery, pests, technique, health report

Track: core · Agent: dev-core · Order: 5 (together with T37) · Needs merged: T35 · Builds against fakes of: light and weather, species knowledge, intelligence, nudge store

## Goal

Make the bot work on why plants decline, not only on when to water them: find and track standing risks, steer plants toward enough light without crying wolf every winter, run recovery and pest protocols as dated tasks, say how to water and how to check for each species class and growing medium, and report monthly whether the household's plants are getting better. All of it is exposed as the `CareAdvisor` protocol, which the engine, the bot and the Mini App already code against through its fake.

If this proves too large for one dev session, a Lead may split it into sections 1, 2 and 5 (risks, light advice, technique and check wording) and sections 3, 4 and 6 (recovery, pests, monthly report).

## You own

- `care/**`, including `care/__init__.py` with `register(container)` and `care/constants.py`
- `tests/care/**`, including `tests/care/__init__.py` and `tests/care/conftest.py`

You own these tables and no others: `standing_risks`, `care_protocols` (pest and recovery state, rescue episodes, stall clocks). The monthly report and its seen and announced flags live in the `package_state` store under the `care` package. Everything else goes through its owner's protocol: services, T30's and T35's engine (real, merged), the light and weather queries, the intelligence protocol and the nudge store's urgent-alert entry point (fakes; T37 builds the real one at the same time, in `engine/nudge_planning/`, which you never touch). You do not edit `app.py`, `config.py`, `db/**`, `domain/**`, `engine/**`, `tests/fakes/**`, `tests/contracts/**`, `tests/conftest.py` or `docs/contracts/**`.

## Read first

`CLAUDE.md`; `docs/contracts/care-advisor.md` (the protocol you implement: standing risks, technique, check wording, best spot, protocols, the monthly report), `care-rules.md` (health rules, media table), `engine.md` (`window_for`, `guarded_advice`, the job registry), `nudges.md` (the urgent-alert method), `services.md` (Inventory placements and distance query, Care, Health, Tasks), `light-weather.md` (per-plant monthly light, verdicts, scorch flag, heatmaps and candidate spots, dark months, heating season, frost forecast), `ai-routes.md` (`PlantIntelligence`: rescue plan and second opinion; the species-knowledge protocol: class, sun tolerance, sensitivity, crown-rot and water-quality marks, dormancy), `domain.md`, `events.md`.

## Build

All rules are plain code over stored facts. Every threshold and interval is in `care/constants.py` with a one-line note; values marked "starting value" are not from the owner's defaults: mark them so in the module, list every one in your report, and label what depends on them as estimates in the interface. Every task occurrence you create uses the engine's `window_for` and an idempotency key, and the system actor. Nothing here calls the AI except the rescue-plan and second-opinion requests in section 3; species facts come from the species-knowledge protocol.

### Shared definitions

- **Light classes** (survival / good growth, mol/m²/day on the level plane): low light 0.5 / 1.5; medium 1 / 3; bright indirect 2 / 5; some direct sun 4 / 8; full sun 8 / 15.
- **Growing-season light** of a plant: the mean daily light of its six brightest months, from the light and weather queries.
- **Dark months:** months whose typical outdoor daily light is under 40% of the yearly maximum, as the light and weather queries report them. Without a location, October to March.
- **Episode:** a stretch that starts when a plant's status leaves healthy and ends when it returns to healthy.
- **Positive sign:** a growth entry, or a photo-comparison outcome of "better", read from the Health protocol (the AI package records every result other than inconclusive there; you never call the AI package for them). Inconclusive comparisons are never recorded and count for nothing.

### 1. Standing risks

Each risk has a kind, a plain-language explanation key, the facts that triggered it, and one fix occurrence (origin risk fix). It is shown on the plant card until resolved. It closes automatically when its trigger no longer holds, or when the admin dismisses it with a reason. Re-evaluation never duplicates an open risk. Evaluate on the events that can change a trigger (plant facts, placement, readings, symptoms, light updated, heating season, frost forecast) and once a day.

| Risk | Opens when |
|---|---|
| No drainage | The pot is recorded without a drainage hole |
| Pot far too large | Pot diameter is more than twice the canopy width and more than 10 cm wider (starting value); both must be known |
| Too dark | Growing-season light is below the class's survival minimum. Never judged on the current month, so winter alone never opens it |
| Scorch risk | The light and weather queries flag scorch for the plant |
| Radiator | The near-radiator flag is set during the heating season |
| Cold draught | A window in the same room that opens for airing is within 1 m of the plant (starting value), and the forecast minimum is at or below 0 °C within 36 hours. Windows that do not open never trigger it |
| Species unknown | The plant has no species |
| Chronically wet | Soil or unknown medium only. A wet reading (true wet, not moist) taken on or after the estimated due day, before the next watering, in two consecutive cycles. Bark, reservoir and water-culture plants never get it |
| Dries too fast | Twice, in two different cycles among the last three: a drooping symptom recorded before the cycle's estimated due day, or a ready reading taken before 60% of the estimated interval (for example at a calibration check) |
| New to the home | Within 14 days of the new-to-home date; its fix is the pest watch in section 4 |

A diagnosis that lists standing risks it noticed opens those risks with the diagnosis as the trigger; they close when the admin dismisses them or the trigger facts are corrected.

### 2. Light advice

- **Best spot.** For a plant that is too dark, low, or at scorch risk, search the heatmaps of every indoor room for candidate spots whose growing-season light reaches the class's good-growth minimum (or, if none does, its survival minimum) and, for a plant at scorch risk, that carry no scorch flag. Return up to three, best first, described in words relative to windows ("on the sill of the south window", "about a metre back from the east window"), each with its light band.
- **Stepped moves.** If a proposed spot's light is more than twice the current spot's, return a stepped move: first a spot roughly halfway in light for 7 days, then the final spot (starting value).
- **Dark months.** In a dark month the bot never calls a spot inadequate. It only compares spots with each other, and if the plant is already in the brightest candidate it says "this is the brightest spot you have".
- **No adequate spot.** If nothing in the home reaches the survival minimum, return that as its own result; never invent a spot.
- **Seasonal look-ahead.** From the plant's monthly light profile, find months where its verdict will change (including a spring rise into scorch risk). Create one advisory occurrence (origin seasonal advice) about three weeks before each change, at most once per season per plant.
- During the first two weeks of an episode, return no "move this plant" advice unless the plant's open diagnosis names light as the cause.

### 3. Recovery

- **Stressed plant: staged plan from its diagnosis.** On a diagnosis for a stressed plant, turn its typed actions into dated occurrences (origin rescue checkpoint): one-off fixes due the day of the diagnosis, checkpoints at day 7 and day 14 asking for the observations the diagnosis names ("new growth", "symptom gone").
- **Critical plant: automatic rescue plan.** When a status-changed event moves a plant into critical, request a rescue plan through `PlantIntelligence` (the Opus route), at most once per episode. When the plan is available, turn its stages into dated checkpoint occurrences. A replacement plan supersedes the open checkpoints of the previous one. Archiving the plant retires them (the Tasks service does this).
- **Guarded plans.** Every watering or feeding step in a staged or rescue plan is shown through `guarded_advice`; a held step becomes a check. No feeding steps (the engine's exceptions apply).
- **Repotting** in a plan is allowed only when the cause is rot, pests, no drainage, a pot far too large, waterlogged soil or a severely root-bound plant. Otherwise the step is held with the reason "repotting adds stress to a struggling plant".
- **Weekly photo.** While a plant is stressed or critical, one photo request (origin photo request) every 7 days, asking for the same angle as last time.
- **Getting better.** Suggest a status upgrade to the admin only when there is a positive sign and 14 days with no new symptom. It moves one level at a time (critical to stressed, stressed to healthy) and never jumps two. The suggestion is a record the card shows; the admin confirms it through the Health service. After an upgrade the engine keeps check-first for one more full cycle; you do nothing for that.
- **Stall.** A plant in an episode with no positive sign for 4 weeks, or for 8 weeks when the day the 4 weeks would end falls in a dark month, triggers one second opinion through `PlantIntelligence` with the full history. The stall clock starts at the start of the episode and restarts at each positive sign and at each second-opinion request, so one stall produces one request.

### 4. Pests

- **Start.** A diagnosis naming a pest type starts a protocol for that plant, recorded in `care_protocols`.
- **Today:** isolate the plant (an occurrence due today).
- **Treatment rounds by pest type:**

  | Pest | Rounds | Days apart |
  |---|---|---|
  | Spider mites | 3 | 5–7 |
  | Mealybug, scale | 4 | 7–10 |
  | Thrips | 4 | 5–7 |
  | Aphids | 3 | 5–7 |
  | Fungus gnats | No spray series: let the top soil dry before watering, and set sticky traps (one occurrence) | — |

  Round 1 is due today; each later round is due the lower bound of the interval after the previous round's completion (happened-at), so with the window of "the due day or one day late" it always lands inside the interval.
- **Neighbours.** Inspect every plant that is within 1 m in the same room, on the same shelf (both plants on a shelf preset, in the same room, within 2 m: the owner's default), or that had a placement within 1 m of this plant's placements in the last 14 days. Each gets an inspection occurrence due today. A neighbour inspection answered "found something" starts that plant's own protocol and raises one urgent alert "pests found next to other plants" through the urgent-alert entry point in `nudges.md`, with an alert key per infested plant and neighbour so a repeat raises nothing new.
- **End.** After the last round, two clean inspections at about +7 and +21 days end the protocol. A finding at any inspection restarts the rounds from today.
- **New to the home.** A pest watch of two inspections, at +7 and +14 days from the new-to-home date.
- During a fungus gnat protocol, technique and check wording say to let the top 2–3 cm dry before watering.

### 5. Technique and check wording

- `check_wording(plant)` returns the check kind, the question, the three answer labels and a method hint, from the plant's medium and class. Unknown class is treated as average; unknown medium as soil.

  | Growing medium and class | The check | Answers | Ready when |
  |---|---|---|---|
  | Soil, moisture-loving | Top 2 cm | dry · still moist · wet | dry |
  | Soil, average | A finger deep (top third) | dry · moist · wet | dry |
  | Soil, drought-tolerant | Whole pot, by skewer to the bottom or by lifting | dry through · moist below · wet | dry through |
  | Bark | Pot weight and root colour | light and silvery · still heavy or green · wet | light and silvery |
  | Clay pebbles with a reservoir | Reservoir | empty · low · fine | empty or low |
  | Water culture | Not checked; the task is a water change or top-up | — | — |

  Method hint by pot depth (starting values): under 12 cm a finger, 12–25 cm a wooden skewer, over 25 cm or a drought-tolerant plant a skewer or the lift test. The bot shows these strings and writes none of its own.
- `technique_for(plant)` returns, from the species profile and pot facts: an amount range, the method and notes.
  - Soil with drainage: soak and drain, or bottom watering for species the profile marks as crown-rot prone; amount 15–25% of the pot volume (a cylinder as deep as it is wide), rounded to 50 ml; "empty the saucer after 15 minutes" when a saucer is recorded.
  - Soil without drainage: measured small amounts of about 10% of the pot volume, and the no-drainage risk referenced.
  - Bark: soak for 10–15 minutes and drain, when light and silvery.
  - Clay pebbles: refill the reservoir to a third with dilute nutrients; flush monthly.
  - Water culture: change or top up the water.
  - A water-quality note (rainwater or filtered, room temperature) for species the profile marks as sensitive.
  - With unknown pot size the amount is labelled as an estimate, never given as a fact.

### 6. Monthly health report

- A monthly job (added to the job registry on the container, `app.md`; the 1st of each month at 06:30 local) builds the report for the previous month as data: plants recovering, stable and declining; status changes; standing risks opened and closed; occurrences done on time (within the window), late (after the latest day) and skipped (latest day in the month, not completed by month end, and not cancelled or superseded by the system); plants declining two months running.
- Recovering: the status improved, or a positive sign and no new symptom. Declining: the status worsened, or a new symptom and no positive sign. Otherwise stable.
- It is a screen with a Home badge and one line in the next care message. It never sends a message of its own. Expose `report_ready()` (unseen and unannounced flags), `latest_report()`, `mark_seen()` (admin opened it: clears the badge) and `mark_announced()` (T37 calls it when the line goes out).

### 7. Registration and conformance

`care/__init__.py` exports `register(container)`, which adds your subscribers (status changed, diagnosis recorded, reading recorded, symptom recorded, growth recorded, placement changed, plant facts changed, light updated, heating season changed, frost forecast) and your jobs (daily risk evaluation, daily stall and look-ahead check, the monthly report). Wire the `CareAdvisor` conformance suite from `tests/contracts/` against your real implementation from `tests/care/`.

## Acceptance criteria

- The `CareAdvisor` conformance suite passes against the real implementation, run from `tests/care/`.
- Each risk has tests on both sides of its trigger, closes when the trigger goes away, and is never duplicated by re-evaluation.
- Too dark: a plant of the medium class whose growing-season light is 1.4 mol/m²/day and whose January light is 0.3 is not flagged in January; one whose growing-season light is 0.8 is flagged.
- Pot far too large: a 30 cm pot with a 12 cm canopy opens it; a 20 cm pot with a 12 cm canopy does not; an unknown canopy width does not.
- Cold draught: a plant 0.8 m from a window that opens, with a forecast minimum of −2 °C in 20 hours, opens it; the same plant beside a window that does not open never does.
- Chronically wet: two consecutive cycles with a wet reading on or after the due day open it for a soil plant; moist readings do not; a reservoir plant with "fine" readings and a bark plant with wet readings never get it.
- Dries too fast: a drooping symptom before the due day in two different cycles opens it; one occurrence does not; a ready reading at a calibration check at 55% of the interval in two cycles opens it.
- Best spot: a fixture home where exactly one area suits the species returns that area in words; a home where nothing reaches survival returns "no adequate spot"; a spot more than twice as bright returns a stepped move; in January a plant already in the brightest spot gets "this is the brightest spot you have" and no inadequacy.
- Look-ahead: one advisory per upcoming verdict change, about three weeks ahead; none for a flat profile; running daily for a simulated year creates no duplicates.
- Rescue: a plant moved to critical produces exactly one rescue-plan request on the intelligence fake; moving to stressed and back to critical within the same episode produces none; a new episode after it returned to healthy produces one. A three-stage plan yields three dated checkpoint occurrences; a replacement plan supersedes them.
- A stressed plant's diagnosis with two typed actions yields two fix occurrences due that day and checkpoints at day 7 and day 14.
- Repotting: a plan step to repot is kept for root rot, for no drainage and for a pot far too large, and held with its reason for overwatering stress without those causes.
- Upgrades: a growth entry and 14 days without new symptoms produce one suggestion from critical to stressed, never to healthy; a new symptom on day 10 prevents it; a "better" photo-comparison outcome read from the Health fake counts as the positive sign.
- Stall: 4 weeks without a positive sign in May produce exactly one second-opinion request; the same in December (a dark month in the fixture) produces none at 4 weeks and one at 8; a growth entry at week 3 restarts the clock.
- Weekly photo request: a stressed plant gets one every 7 days and none once healthy.
- Pests: spider mites on a fixture room create isolation, three rounds each due 5 days after the previous completion with a window to day 6, and inspections for exactly the plants within 1 m, on the same shelf, or placed within 1 m in the last 14 days (including one in another room it stood beside 10 days ago); mealybug creates four rounds 7 days apart; fungus gnats create traps and no rounds; two clean inspections at +7 and +21 end it; a finding at +7 restarts the rounds; a finding on a neighbour starts its protocol and raises one urgent alert.
- New to the home: two pest-watch inspections at +7 and +14.
- Check wording: each of the six table rows returns exactly the labels shown; unknown class returns the average row; unknown medium returns soil.
- `technique_for` covers each pot size class, both drainage cases, a saucer, bark, clay pebbles, water culture and a sensitive species; with unknown pot size the amount is labelled an estimate.
- Monthly report: it reconciles with a hand-built fixture, including on-time versus late versus skipped; it sends nothing; `report_ready` is true until `mark_announced` and `mark_seen` are called; running the job twice for one month produces one report.
- The only calls to the intelligence fake are the rescue plan and the second opinion; photo-comparison outcomes come from the Health service; every other test asserts zero intelligence calls.
- `make check-scope PKG=care` passes.

## Out of scope

Deciding when to water and the guards (T30); windows and occurrences (T35); care days and message planning (T37); prompt wording and the plans' contents (T21, T31); how any of this looks in Telegram or the Mini App (T40, T50, T33); light and weather computation (T11, T20).
