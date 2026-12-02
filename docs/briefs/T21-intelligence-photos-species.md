# T21 — Intelligence I: identification, Pl@ntNet, species knowledge, the analyses cache

Track: ai · Agent: dev-ai · Order: 2 · Needs merged: T12 · Builds against fakes of: services, photos

## Goal

Turn photos of an unknown plant into an identity (or a plain "unknown") and give every plant a species profile expressed as classes the code can check: grounded by a reviewed seed table, bounded by sanity limits, resolved through synonyms, kept at genus level where care does not differ, and regenerable by the admin with a note. Build the analyses cache every photo route reuses. This is the species-knowledge protocol plus the identification part that T25 later composes into `PlantIntelligence`.

## You own

- `ai/wiring/species.py` (your `register(container)`)
- `ai/identify.py`, `ai/plantnet.py`, `ai/species.py`, `ai/species_seed.py`, `ai/species_bounds.py`, `ai/analyses.py`, `ai/images.py`, `ai/schemas/__init__.py`, `ai/schemas/identify.py`, `ai/schemas/species.py`
- `ai/data/genus_seed.csv`, `ai/data/synonyms.csv`
- `ai/prompts/identify_v1.md`, `ai/prompts/species_v1.md`
- `tests/ai/species/**` (including its own `conftest.py`, `__init__.py` if the project's test layout needs it, `snapshots/`, and `test_conformance_species.py`), `tests/ai/live/test_species_live.py`

Source paths are relative to `src/plantnurse/`. Do not edit T12's files (`ai/__init__.py`, `ai/register.py`, `ai/wiring/__init__.py`, the gateway, layout, fence, clamp, ledger, fake client, `tests/ai/conftest.py`); if one needs a change, ask under "Requests" in your report. This task writes the ai tables `species_profiles`, `species_synonyms` and `analyses`. Plants and photos belong to services: reach them only through the Inventory and Photos protocols. A column you need that does not exist goes in `package_state` and into your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/ai-routes.md` (the species-knowledge protocol, the identification part of `PlantIntelligence`, route schemas), `domain.md` (light classes, sun tolerance, sensitivity classes, the ai tables), `services.md` (Inventory, Photos including the stored copy for a given size, Household for the Pl@ntNet switch, the Actor rule), `events.md` (the profile-changed event), `config.md` (Pl@ntNet key, AI settings).
- T12's gateway, layout, fence, clamp, ledger and fake client, and how `ai/wiring/` registration works.
- The fakes in `tests/fakes/` for services and photos.
- Load the `claude-api` skill and re-read vision input, structured outputs, streaming and `stop_reason` handling in its Python README. Read Pl@ntNet's current API documentation before writing the adapter.

## Build

### Rules every flow in this task follows

- Requests use T12's layout: system = shared A + this route's R with one 5-minute breakpoint; the user message holds the images and the input. Every user-written or model-written value (caption, the admin's note) goes through `fence()` with its cap.
- **Images (`ai/images.py`).** Photos are stored as an original plus working copies at 1568 px and 2576 px on the long edge. Ask the Photos protocol for the stored copy at the route's cap (`identify`: 1568 px) and send those bytes unchanged. Never resize or re-encode in `ai/`. T25, T31 and T36 reuse this helper.
- **Analyses cache (`ai/analyses.py`).** A result is stored in `analyses` under a key built from: the ordered list of image hashes, the route, the model, the effort, the shared prompt version, the route prompt version, the schema hash, the caption (hashed), and any extra key parts the caller adds (T25 adds a plant-facts hash and an episode ID). A repeat request with the same key returns the stored result with no API call. Results served by a fallback model, refused, truncated or invalid are never stored. The module also offers "discard analyses that used photo X" and "discard analyses for plant Y" for T25's deletion subscribers.
- **Clamping.** Schemas have no length or range limits. Code clamps confidences to 0–1 and list lengths to their caps and counts every clamp through the ledger.
- **Unknown is an answer.** Where the evidence does not support a genus, return unknown. Never fill a field with a guess.

### 1. Identify (route `identify`)

Input: one to three stored photos of one plant (the member chose them when an album had more) and an optional caption. Output: up to three candidates (scientific name, genus, common name, confidence 0–1, distinguishing features seen, look-alikes), or `unknown` when the model cannot name even a genus; visible health observations; a rough pot estimate; the view type of each photo (whole plant, close-up, detail); advice for a better photo when confidence is low. Two albums that share a first image but differ in the second are different questions and get different results. When the call is refused, fails or is truncated, the result is `unknown` with the reason: this non-model path is what the design relies on, since server-side fallbacks cover few likely refusals.

### 2. Pl@ntNet second source (`ai/plantnet.py`)

Optional. Active only when its API key is configured and the household's Pl@ntNet switch is on; both are checked at the moment of dispatch, so a request queued while on and dispatched after the switch was turned off is not sent. With the switch off, no photo leaves the server for Pl@ntNet. Agreement or disagreement is merged into the candidate list and shown with its source. Tests mock the HTTP layer; no test reaches the network.

### 3. Species knowledge (route `species_profile`, structured and streamed)

- **Profile as classes.** `get_or_create(name)` normalises the name, resolves synonyms, and returns the stored profile or generates one. The profile holds: light class (one of the five in `domain.md`: low light, medium, bright indirect, some direct sun, full sun) and direct-sun tolerance; watering sensitivity class (drought-tolerant, average, moisture-loving), seasonal base intervals in days, watering method and amount guidance by pot size, a water-quality note where it matters; humidity need and whether misting helps; temperature minimum and maximum in °C and frost tenderness; feeding months and interval; repotting interval; common pests; toxicity to cats, dogs and children with a short note; dormancy months and signs; common problems with likely causes; recovery signs. The model never supplies light numbers.
- **Light values for callers.** The profile exposes the light class and the direct-sun tolerance as plain typed fields. Light verdict and risk queries take those two values as arguments, so callers (the engine, the care package, the bot) read them from the profile and pass them on; the light track never calls the ai package.
- **Sanity bounds in code** (`ai/species_bounds.py`, starting values, marked as such and listed in your report): base interval 2–60 days, temperature minimum −20 to 20 °C, maximum 15–45 °C, feeding interval 7–120 days, repot interval 6–60 months. A value outside its bound is rejected (not clamped), replaced by the seed-table or generic value, and the profile is flagged with the reason.
- **Seed table** `ai/data/genus_seed.csv`: about forty common houseplant genera (for example Monstera, Ficus, Dracaena including the former Sansevieria, Epipremnum, Philodendron, Calathea and Goeppertia, Maranta, Spathiphyllum, Zamioculcas, Chlorophytum, Aloe, Echeveria, Crassula, Haworthia, Opuntia and other cacti, Phalaenopsis, Nephrolepis, Adiantum, Begonia, Pilea, Peperomia, Hoya, Aglaonema, Dieffenbachia, Anthurium, Schefflera, Strelitzia, Alocasia, Tradescantia, Ocimum). Columns: genus, light class, direct-sun tolerance, watering sensitivity, toxicity to cats, dogs and children, whether care differs by species, source, `reviewed` (always `false` from you). Draft it from one named reference per column and cite it in the source column (for example the RHS plant guides for care classes and the ASPCA toxic and non-toxic plant lists for toxicity). The owner reviews it before release.
- **Seed check.** Each generated profile is compared with its genus row. It is flagged when the watering sensitivity differs, when the light class is more than one class away, or when the model's toxicity is milder than the seed's. Where toxicity disagrees, the stored value is the more cautious one.
- **Synonyms** `ai/data/synonyms.csv`, loaded idempotently into `species_synonyms` at startup: renamed genera and species resolve to one profile (Sansevieria → Dracaena, Calathea species moved to Goeppertia, Scindapsus aureus → Epipremnum aureum, and the others you find).
- **Genus level by default.** A profile is keyed by genus unless the seed row says care differs by species. A plant with no reliable genus gets the built-in conservative "unknown houseplant" profile (average sensitivity, bright indirect light, low sun tolerance, check the soil first), with no API call. A refused or failed generation returns the seed row as an unreviewed profile, or the generic profile when there is no seed row.
- **Review state.** Callers can tell reviewed from unreviewed and flagged from clean, so the interface labels unreviewed thresholds as estimates. A profile records the prompt versions that produced it.
- **"This profile looks wrong."** The species-knowledge protocol exposes exactly one method for this: `regenerate_with_note(name, note, actor)`. It is admin-only (checked on the `Actor`), sends the admin's note fenced and capped at 500 characters, stores the new profile as a new version, keeps the old one as history, and emits the profile-changed event so dependent thresholds update. The button that calls it lives in the bot; build nothing bot-side.

### 4. Protocols and registration

`ai/species.py` implements the species-knowledge protocol from `ai-routes.md`. `ai/identify.py` implements the identification operation with the signature `PlantIntelligence` uses, so T25 can compose it into the full protocol. `ai/wiring/species.py` registers both and the synonym loader.

### 5. Live tests (marked `live`; write, do not run)

One identification of a canned photo and one profile generation. Expected cost about $0.10.

## Acceptance criteria

1. With the fake client, identify and profile generation send the expected route, the images inside the user message, and parse a valid scripted response into their typed results; an invalid response, a refusal and `max_tokens` each become typed results with no exception.
2. Images: a test asserts the bytes sent equal the stored 1568 px copy the Photos fake returned, unchanged.
3. Analyses cache: the same ordered image set twice gives one API call; the same images in a different order, a different caption, a different effort or a different prompt version each give a new call; a fallback-served or refused result is not stored (the next request calls again).
4. An unidentifiable photo (scripted) yields `unknown` and the generic profile with no `species_profile` call; a refused identification yields `unknown` with the reason.
5. Pl@ntNet: no key, or a key with the switch off, makes no request; a request queued while on and dispatched after the switch is turned off is not sent (socket-blocked tests).
6. Bounds: a scripted profile with a base interval of 400 days is rejected for that field, takes the seed value and is flagged.
7. Seed check: a profile whose watering sensitivity differs from the seed row is flagged; a model toxicity of "non-toxic" against a seed of "toxic" stores "toxic" and flags.
8. Synonyms: "Sansevieria trifasciata" and "Dracaena trifasciata" resolve to one profile with one API call; a genus-level profile serves two species of a genus whose seed row says care does not differ.
9. The seed table has at least forty rows, every row has a source and `reviewed=false`, and a test loads and validates it.
10. The profile exposes light class and direct-sun tolerance as typed fields, including on the generic and seed-fallback profiles.
11. `regenerate_with_note`: a helper actor is refused; the admin's call stores a new version, keeps the old as history, places the note only inside a fence, and emits the profile-changed event. No other regeneration entry point exists.
12. The species-knowledge conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/ai/species/test_conformance_species.py`.
13. Wire snapshots for `identify` and `species_profile` with canned inputs are stored and pass, and for each of those routes T12's schema-walk helper finds no length or range limits in the real schema and the cache markers on the wire match the route table.
14. Every starting value you chose (bounds, caps) is marked as one and listed in your report.
15. The live tests exist, are marked `live` and skipped by default, and your report lists them with the expected cost.
16. `make check-scope PKG=ai` passes.

## Out of scope

Diagnosis, rescue plan, second opinion, the dossier, late results and deletion subscribers (T25). Decisions, chat and reviews (T31, T36). Any Telegram code, including the "looks wrong" button and the "working" state (bot). The light thresholds behind the classes (light track and domain constants).
