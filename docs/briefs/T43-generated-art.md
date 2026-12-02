# T43 — Generated art (Meta Muse Image)

Track: light · Agent: dev-sun · Order: 4 (together with T32) · Needs merged: T27 · Builds against fakes of: inventory

## Goal

Use the owner's Meta AI API credit to give the bot a small, consistent set of decorative images, generated once, approved by the admin one by one, and reused for good. A generated image never carries text, numbers or data, and none is used anywhere until the admin has approved it. This package implements the **ArtLibrary** protocol.

## You own

- `src/plantnurse/art/` and every file in it, including `art/__init__.py`.
- `tests/art/` and every file in it, including `tests/art/__init__.py` (if the test layout uses one), `tests/art/conftest.py` and recorded HTTP fixtures under `tests/art/fixtures/`.

You are the only package that reads or writes the `art_assets` table (with its approval state). If you need a column that does not exist, keep the data in `package_state` through the state API and say so in your report.

## Read first

- `CLAUDE.md`.
- `docs/contracts/art.md`: the ArtLibrary protocol, asset keys and kinds, approval states.
- `docs/contracts/domain.md`: the `art_assets` table.
- `docs/contracts/services.md`: Inventory (the species present in the inventory) and the Actor rule and role matrix.
- `docs/contracts/config.md`: the Meta key, the art switch, the image cap.
- `docs/contracts/app.md`.
- Meta's current developer documentation for the image model: start at `https://dev.meta.ai/models/muse-image/` and follow it to the API reference and the data-use or retention terms. The plan verified only that the model exists, costs $0.01 per image, and supports generation, editing and reference images. Base URL, model ID, authentication, parameters, limits and usage policy are yours to confirm. If the real API cannot do what this brief assumes, stop and report instead of improvising.

## Build

### 1. Provider

`ArtProvider.generate(prompt, size, reference=None) -> bytes`. One implementation for Meta over httpx (timeouts, at most 3 retries with backoff, a generic client name with no contact details) and a null provider. With no Meta key, or with the art switch off, the null provider is used and nothing else changes: renderers fall back to their built-in flat style.

### 2. House style

One versioned style prompt that makes every asset look like one family and forbids text, letters, numbers, logos and watermarks. Per-asset prompts add only the subject.

### 3. Catalogue

Keys and kinds as defined in `art.md`:

- one species illustration per species present in the inventory;
- interface illustrations for onboarding steps and empty states;
- card backdrops;
- bot avatar and Mini App splash candidates.

There are no care-message banners and no seasonal or weather banners. Care messages carry no image.

### 4. Approval

- Every generated asset is stored as **pending**. The admin approves or rejects each one; the bot's Settings screen (built elsewhere) shows `pending()` with each image and calls `approve(key, actor)` or `reject(key, actor)`.
- Approve and reject check the Actor in this service: only the admin may do either; a helper or the system actor gets a permission error.
- A rejected asset may be regenerated. When an approved asset is regenerated or restyled, the old approved version keeps being served until the new one is approved.
- Each pending item carries the note "Check for stray letters, numbers or watermarks before approving", because the automatic check cannot see them (item 8).

### 5. Library

`get(asset_key)` returns the stored file of the **approved** version, or nothing. It never generates and never returns a pending or rejected asset. Assets are stored under the data directory and recorded in `art_assets` with style version, approval state, cost, and the Telegram file ID once the bot has uploaded it.

### 6. Generation jobs

`generate_missing()` creates whatever the catalogue lacks; `regenerate(asset_key)`; `restyle()` after a style version bump. All are explicit admin actions with an Actor check; none runs automatically. A new species in the inventory adds one missing asset, generated only on the next `generate_missing()`.

### 7. Spend guard

A configured cap on total generated images (default 500). Each successful image is counted with its cost ($0.01). At the cap, generation stops with a clear message. Failed generations are not counted.

### 8. Output check and its limits

- Reject the result and retry once if it is empty or cannot be decoded, has the wrong size, or is nearly uniform (luminance standard deviation under 4 on a 0–255 scale). A second failure is recorded as failed and not counted.
- The check cannot detect stray lettering, watermarks or unsuitable content. That is why every asset waits for the admin's approval. Say so in the module docstring.

### 9. Privacy

Prompts contain species names and generic scene descriptions only: no household names, member names, nicknames, rooms, locations or user text. `disclosure()` returns the line Help shows when art is on: "Species names and scenery descriptions are sent to Meta to generate decorative images."

### 10. Plant portrait: unavailable

- A stylised edit of a household photo would send that photo to Meta. It stays unavailable until Meta's retention terms are confirmed and quoted.
- Implement it behind a constant `PORTRAIT_TERMS` holding the quoted terms, their URL and the date checked, set to `None`. While it is `None`, no code path can send a household photo to Meta, whatever any flag says. Do not set it yourself: if you find the terms, quote them with URL and date in your report for the owner to decide.
- When it is set later, the option's description must quote the terms and say the photo is sent to Meta. The health timeline never uses portraits.

### 11. Registration

`art/__init__.py` exports `register(container)`, which binds the ArtLibrary implementation and the provider chosen by configuration.

## Acceptance criteria

1. With no key, or with the art switch off, every code path uses the null provider and makes no request (socket-blocked test).
2. `get()` never triggers generation (asserted with a provider spy).
3. A newly generated asset is pending and `get()` returns nothing for it; after the admin approves it, `get()` returns it; after the admin rejects it, `get()` returns nothing and `regenerate` is allowed. Approve or reject by a helper or the system actor raises a permission error and changes nothing.
4. Regenerating an approved asset keeps serving the old version until the new one is approved.
5. `generate_missing()` run twice generates each asset once. Adding a species adds exactly one pending asset after the next run. A style version bump leaves existing assets in place until `restyle()` is called.
6. The catalogue contains no care-message, seasonal or weather banner (a test fails on any such key or kind).
7. The spend guard stops at the cap with a message, counts only successful images, and records $0.01 per image.
8. The output check rejects an empty, a wrong-size and a uniform image and retries once; a second failure is recorded and not counted. A fixture image containing drawn letters passes the check and still lands as pending, which documents the limit.
9. A test scans every prompt the catalogue can produce and fails if it contains any household, member, room, location, nickname or user-text value from the sample household.
10. With `PORTRAIT_TERMS = None`, the portrait path is unreachable even with its flag on, and no household photo bytes reach the provider (asserted with a spy).
11. The Meta provider is tested against recorded responses that match Meta's documented format. Your report names the documentation pages used and the confirmed base URL, model ID, authentication and parameters, and what you found about retention.
12. The ArtLibrary conformance suite from `tests/contracts/` passes against the real implementation, wired from `tests/art/`.
13. `make check-scope PKG=art` passes. You run no live generation; your report gives the exact command the Lead can run once the owner approves spending credit.

## Out of scope

Drawing text or data on images (T32), the Settings screens and buttons for approval and generation (T50), sending images in Telegram.
