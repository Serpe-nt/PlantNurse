# Art: the approved image library (Meta Muse Image)

Code: `plantnurse.domain.art` (protocol, DTOs, key grammar, the constants below; T02). Implementation: `plantnurse.art` (T43). Package constants (style prompt, `PORTRAIT_TERMS`): `plantnurse.art.constants`.

A small, fixed set of decorative images, generated once on the owner's Meta credit, approved by the admin one by one, reused for good. A generated image never carries text, numbers or data; code draws those (`render.md`). Nothing is used until the admin approves it.

## Protocol: ArtLibrary

```python
class ArtLibrary(Protocol):
    async def get(self, key: AssetKey) -> ArtImage | None: ...
    async def pending(self) -> tuple[PendingArt, ...]: ...
    async def approve(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset: ...
    async def reject(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset: ...
    async def generate_missing(self, actor: Actor) -> GenerationReport: ...
    async def regenerate(self, actor: Actor, asset_id: ArtAssetId) -> ArtAsset: ...
    async def restyle(self, actor: Actor) -> GenerationReport: ...
    async def usage(self) -> ArtUsage: ...
    async def disclosure(self, *, lang: Language = Language.en) -> str | None: ...
    async def set_file_id(self, asset_id: ArtAssetId, file_id: str | None) -> None: ...
    async def verify_store(self) -> ArtStoreReport: ...
```

```python
class ArtAsset(BaseModel):              # one version of one key: one art_assets row
    asset_id: ArtAssetId
    key: AssetKey
    version: int                        # 1, 2, … per key
    kind: ArtKind
    style_version: str
    state: ArtState
    sha256: str | None                  # None when failed
    cost_usd: Decimal                   # ART_IMAGE_COST_USD for a stored image; 0 when failed
    telegram_file_id: str | None
    created_at: datetime
    decided_by: MemberId | None         # the admin who approved or rejected
    decided_at: datetime | None

class ArtImage(BaseModel):              # what get() serves: an approved version
    asset_id: ArtAssetId
    key: AssetKey
    version: int
    kind: ArtKind
    path: Path                          # absolute, under DATA_DIR/art
    sha256: str
    width: int
    height: int
    telegram_file_id: str | None

class PendingArt(BaseModel):
    asset: ArtAsset
    path: Path                          # absolute; the bot shows this file
    served_asset_id: ArtAssetId | None  # the approved version get() keeps serving until this one is approved
    note: str = APPROVAL_NOTE

class ArtUsage(BaseModel):
    generated: int                      # images stored ever (pending, approved, rejected); counts against the cap
    cap: int
    cost_usd: Decimal                   # sum of cost_usd over all rows
    pending: int
    missing: int                        # keys generate_missing would generate now
    key_configured: bool                # a Meta key is configured (Settings.has_meta_key)
    art_on: bool                        # household setting
    generation_available: bool          # key_configured and art_on and generated < cap
    portrait_available: bool            # always False while PORTRAIT_TERMS is None

class GenerationReport(BaseModel):
    generated: tuple[ArtAsset, ...]     # new pending versions, in generation order
    failed: tuple[AssetKey, ...]        # keys whose attempt ended as a failed row
    stopped_at_cap: bool
    stopped_on_errors: bool             # provider failed for PROVIDER_FAILURE_STOP keys in a row
    usage: ArtUsage                     # after the run

class ArtFileProblem(BaseModel):
    asset_id: ArtAssetId
    key: AssetKey
    problem: Literal["missing", "hash_mismatch"]

class ArtStoreReport(BaseModel):
    checked: int                        # rows with a file
    problems: tuple[ArtFileProblem, ...]
    ok: bool                            # no problems
```

```python
# plantnurse.domain.art: constants and one pure function
UI_ASSETS: tuple[tuple[str, str], ...]              # (area, name), table below, in this order
BACKDROP_COUNT: int = 3                             # starting value
AVATAR_CANDIDATES: int = 3                          # starting value
SPLASH_CANDIDATES: int = 2                          # starting value
ART_SIZES: Mapping[ArtKind, tuple[int, int]]        # (width, height), table below
ART_IMAGE_COST_USD: Decimal = Decimal("0.01")       # Meta Muse Image price per image (PLAN §17)
APPROVAL_NOTE: str = "Check for stray letters, numbers or watermarks before approving"
DISCLOSURE: str = "Species names and scenery descriptions are sent to Meta to generate decorative images."
# Each text in each language (i18n.md); English is the constant itself.
APPROVAL_NOTE_TEXT: Mapping[Language, str]  # uk: "Перед схваленням перевірте, чи немає випадкових літер, цифр або водяних знаків"
DISCLOSURE_TEXT: Mapping[Language, str]  # uk: "Назви видів і описи краєвидів надсилаються до Meta для створення декоративних зображень."

def asset_kind(key: str) -> ArtKind: ...            # sync; ValidationFailed("key", ...) when the key breaks the grammar
```

## Asset keys and kinds

```
AssetKey := "species:" SpeciesKey                  -> species_illustration
          | "ui:" area "." name                    -> interface_illustration   ((area, name) in UI_ASSETS)
          | "backdrop:" n   (1 ≤ n ≤ BACKDROP_COUNT)     -> card_backdrop
          | "avatar:" n     (1 ≤ n ≤ AVATAR_CANDIDATES)  -> avatar
          | "splash:" n     (1 ≤ n ≤ SPLASH_CANDIDATES)  -> splash
```

- `SpeciesKey` as in `domain.md` §1, and ASCII only here: a plant whose key has other letters (Cyrillic) gets no species illustration (QA round 5, 2026-12-16). Lower case, single spaces, no leading or trailing space, 1–64 characters, equal to its own normalisation. `n` is a decimal integer without leading zeros. Nothing else is a key.
- `UI_ASSETS` (fixed; used by T50 on onboarding, the welcome tour and empty states):

| Area | Names, in order |
|---|---|
| `onboarding` | `welcome`, `city`, `room`, `first_plant`, `members` |
| `tour` | `about`, `messages`, `switches` (the three welcome-tour screens) |
| `empty` | `plants`, `rooms`, `today`, `triage`, `photos`, `report` |

- `ART_SIZES` (starting values; the aspect ratio is binding; T43 confirms Meta supports them and reports the nearest supported size if not):

| `ArtKind` | W × H px | Used by |
|---|---|---|
| `species_illustration` | 1024 × 1024 | plant card without a photo (Render) |
| `interface_illustration` | 1024 × 1024 | onboarding, tour, empty states (T50) |
| `card_backdrop` | 1024 × 1280 (4:5, as the 1080 × 1350 card) | plant card (Render) |
| `avatar` | 1024 × 1024 | bot profile photo (`scripts/set_bot_profile.py`, T50) |
| `splash` | 1080 × 1920 (9:16) | Mini App splash candidate (no consumer yet) |

- **Catalogue** (what `generate_missing` may create): `species:<key>` for each distinct non-null `species_key` of a non-archived plant (`Inventory.plants()`), then every `UI_ASSETS` key, then `backdrop:1…`, `avatar:1…`, `splash:1…`. Generation order is exactly that: species keys ascending, then the rest in the order listed. There is no care-message, nudge, seasonal or weather banner key or kind.

### Rules

1. **States** (`ArtState`). A generated image is stored as `pending`. `pending → approved` or `pending → rejected` by the admin; an attempt that produced no stored image is a `failed` row (no file, `sha256 = None`, cost 0). Each attempt is a new row with the next `version` for its key. At most one `pending` version per key (a partial unique index on `art_assets (key)` where `state = 'pending'`, `domain.md` §7).
2. **Served version.** For a key, the served version is its `approved` row with the highest `version`. A newer pending version never replaces it until approved; a rejected one never does.
3. **`get(key)`** returns the served version as `ArtImage` when the household setting `art_on` is true, whatever the Meta key; `None` when `art_on` is false, when the key has no approved version, or when the served file is missing (it never falls back to an older version and never regenerates). It never calls the provider and never returns a pending, rejected or failed version. A key that breaks the grammar raises `ValidationFailed("key", ...)`.
4. **`pending()`** lists every pending version, oldest `created_at` first, then key; each with `APPROVAL_NOTE` and the served version it would replace (the bot shows `APPROVAL_NOTE_TEXT[reader's language]`). It never calls the provider.
5. **`approve` / `reject`** (admin only). A helper, a stranger or the system actor gets `PermissionDenied` and nothing changes. `approve`: pending → approved, stores `decided_by` and `decided_at`, and `get(key)` serves it from then on; an already approved version is returned unchanged. `reject`: pending → rejected, deletes the file unless another row with a path still references the same `sha256`, sets `path` to null; an already rejected version is returned unchanged. Any other transition raises `Refused("not_pending")`. Each state change writes one `art_asset_decided {key, version, state}` event (`events.md`) in the same transaction; an unchanged repeat writes none. Unknown `asset_id`: `NotFound`. The `asset_id` names one exact version, so a stale button can never approve an image the admin has not seen.
6. **Generation methods** (`generate_missing`, `regenerate`, `restyle`): admin only, explicit, never run by a job or on start. Checks in this order, each refusal changing nothing and making no request: actor not admin → `PermissionDenied`; no Meta key (`Settings.has_meta_key` false, `config.md`) → `Refused("no_key")`; `art_on` false → `Refused("art_off")`; another generation call still running → `Refused("already_running")`; `usage().generated >= cap` → `Refused("cap_reached", "<generated> of <cap> images generated")`.
7. **`generate_missing(actor)`** generates, in catalogue order, every key that has no `pending`, `approved` or `rejected` version (a key whose only rows are failed counts as missing; a rejected key is regenerated only by `regenerate`). Run twice, the second run generates nothing. A species added to the inventory adds exactly one key, generated on the next run. When `generated` reaches the cap mid-run it stops with `stopped_at_cap = True`. After `PROVIDER_FAILURE_STOP` (starting value 3) consecutive provider failures it stops with `stopped_on_errors = True`.
8. **`regenerate(actor, asset_id)`** makes the next version of that asset's key and returns it (`pending`, or `failed` after rule 11). Further refusals after rule 6: the key has a pending version → `Refused("already_pending")`; the key is no longer in the catalogue → `Refused("not_in_catalogue")`. Regenerating an approved key keeps serving the old version until the new one is approved.
9. **`restyle(actor)`** after a bump of `STYLE_VERSION`: generates a new version for every key whose served version has an older `style_version` and that has no pending version, in catalogue order, with the same cap and error stops as rule 7. A style bump alone changes nothing: existing assets keep being served until `restyle` runs and the new versions are approved.
10. **Spend guard.** `cap` = `DEFAULTS.art_image_cap` (500). `generated` counts stored images ever (pending, approved, rejected rows); failed rows are not counted. Each stored image records `cost_usd = ART_IMAGE_COST_USD`. Generation never starts an attempt that would take `generated` past the cap.
11. **Output check.** A provider result is rejected when it is empty or cannot be decoded as PNG, JPEG or WebP, when its aspect ratio differs from that of `ART_SIZES[kind]` by more than 1 % or it is smaller than `ART_SIZES[kind]` in either dimension (Meta treats the requested size as an aspect ratio only), or when it is nearly uniform (standard deviation of 8-bit luminance under 4). A rejected result is retried once; a second rejection, or a provider error after the provider's own retries, records a `failed` row, not counted. The check cannot see stray lettering, watermarks or unsuitable content; that is why every asset waits for approval (state it in the module docstring).
12. **Files.** A result already at `ART_SIZES[kind]` is stored as exactly the provider's bytes; any other accepted result is resized to `ART_SIZES[kind]` (Pillow, Lanczos, centre-cropped to the exact ratio first) and stored as PNG. Stored files live at `<Settings.art_dir>/<sha256[:2]>/<sha256>.<ext>` (`DATA_DIR/art`) (`png`, `jpg` or `webp` by detected format), content-addressed by the SHA-256 of those bytes. The file is written before its row is committed. `art_assets.path` is relative to `DATA_DIR` and null for failed and rejected rows (`domain.md` §7); DTO paths are absolute. `DATA_DIR/art` is part of every backup (hard links, `app.md` §9); after a restore, `scripts/restore.py` calls `verify_store()`.
13. **`set_file_id(asset_id, file_id)`** stores the Telegram file ID the bot got when it uploaded that version (`None` clears it after Telegram rejects it). No actor; `NotFound` for an unknown ID; idempotent. `get` returns it with the image.
14. **`verify_store()`** checks every row with a path: the file exists and its SHA-256 equals `sha256`. It reports, changes nothing and never calls the provider. It works in a container that was built but never prepared or started (`build_app` with `telegram_transport=None` and `ai_client=None`, `app.md` §4), which is how `scripts/restore.py` and `scripts/doctor.py` call it, through `container.get(ArtLibrary)` when art is registered.
15. **Without a key, with art off.** No Meta key: the null provider is bound and no request to Meta is ever made; already approved assets are still served while `art_on` is true. `art_on` false (the default): `get()` returns `None` for every key, so renderers and screens use their built-in flat style; generation refuses with `art_off`. The bot's Settings → Art section, which holds the household Art on/off switch (`Household.update_settings`, `art_on`; T50), is shown only to the admin and only when `usage().key_configured` (`Settings.has_meta_key`).
16. **Prompts and privacy.** A prompt is `STYLE_PROMPT` (versioned by `STYLE_VERSION`; one house style that forbids text, letters, numbers, logos and watermarks) plus a subject. Subjects are constants in `plantnurse.art.constants`, except species subjects, which are one constant template filled with the species key. A prompt is a pure function of (key, `STYLE_VERSION`): no nickname, species display name, member name, room, location, note, chat or other user text ever enters it. `art_assets.prompt_hash` = `content_hash({"style_version": ..., "prompt": ...})`. Logs carry key, version and prompt hash only.
17. **`disclosure(lang)`** returns `DISCLOSURE_TEXT[lang]` (English: `DISCLOSURE`) when `art_on` is true and a Meta key is configured, otherwise `None`. Help (T50) shows it.
18. **Forbidden uses.** Art is never placed in a care message, reminder, alert or any nudge; never on the health timeline; never where a household photo is expected (timeline, photo comparison, diagnosis or any AI route); never used to carry text or data; never shown to anyone except the admin before approval.
19. **Plant portrait: unavailable.** `PORTRAIT_TERMS` in `plantnurse.art.constants` holds Meta's quoted retention terms, their URL and the date checked; it is `None` and only the owner may change it. While it is `None` no code path sends household photo bytes to Meta, whatever any flag says. No `ArtLibrary` method accepts a photo or an `AttachmentId`; adding a portrait method is a contract change. `usage().portrait_available` is `False`; T50 shows the option unavailable with "Waiting for Meta's data-retention terms."
20. **Provided by** T43 (`art.register(container)` binds ArtLibrary and the provider chosen by configuration; no jobs and no subscribers; the only event is `art_asset_decided`, rule 5). **Consumed by** Render (`get` only, T32); the bot (T50: Settings → Art with `pending`, `approve`, `reject`, `generate_missing`, `regenerate`; Stats with `usage`; Help with `disclosure`; onboarding, tour and empty states with `get` and `set_file_id`; `scripts/set_bot_profile.py` with the lowest-numbered approved `avatar:<n>`); T13 (`BotDeps.art`); `scripts/restore.py` and `scripts/doctor.py` (`verify_store`, T41). Fake: `FakeArtLibrary` in `tests/fakes/art.py` (T04).

## Provider interface (internal to art; not a protocol)

```python
# plantnurse.art.provider
class ArtProvider(Protocol):
    async def generate(self, prompt: str, size: tuple[int, int], reference: bytes | None = None) -> bytes: ...
```

- Two implementations, both in `plantnurse.art`: `MetaProvider` (httpx; timeouts; at most 3 retries with backoff on connection errors, timeouts, 429 and 5xx; a generic client name with no contact details) and `NullProvider` (raises without any network access). `register` binds `MetaProvider` when `Settings.has_meta_key` is true, else `NullProvider`. Base URL, model ID, authentication and parameters are T43's to confirm in Meta's current documentation.
- It is not part of the shared contract: only the art package calls it, so T04 builds no fake or suite for it; T43 tests it against recorded responses.
- `reference` is only ever the bytes of a file under `DATA_DIR/art` (a style anchor); never a household photo and never a Render output (which contains household photos).

## Module function for the doctor

```python
# plantnurse.art.probe
async def check_meta_key(api_key: str, client: httpx.AsyncClient) -> tuple[Literal["pass", "fail", "skip"], str]: ...
```

A key check that spends nothing according to Meta's documentation; if no such call exists it returns `("skip", reason)` without a request. The reason never contains the key. `scripts/doctor.py` (T41) calls it when `META_API_KEY` is set and reports `SKIP` when the art package is absent.

## Conformance (`ArtLibraryConformance`, `tests/contracts/art.py`)

Checked through the protocol only. `arrange` must offer: admin, helper and system actors; `art_on` on or off; Meta key configured or not; a cap override; a scripted provider (good image, empty, wrong size, uniform, error); adding and archiving a plant with a species key; a style version bump; deleting a stored file.

1. `art_on` false: `get` returns `None` for every key, including an approved one; each generation method raises `Refused("art_off")` and the provider records no call.
2. No key, `art_on` true: each generation method raises `Refused("no_key")`; an asset approved earlier is still returned by `get`.
3. `generate_missing` by the admin: every catalogue key gets exactly one pending version; `get` returns `None` for each; `pending()` lists them with `note == APPROVAL_NOTE`; every key satisfies `asset_kind(key) == asset.kind`; no key or kind contains "banner", "season", "weather", "nudge" or "care_message". A second run generates nothing.
4. Approve by the admin: `get` returns that version with `sha256` equal to the SHA-256 of the file at `path`, size `ART_SIZES[kind]`, path under `DATA_DIR/art`, and one `art_asset_decided` event exists. Approving it again returns it unchanged and writes no event.
5. Approve or reject by a helper or the system actor raises `PermissionDenied` and the asset stays pending; generation by them raises `PermissionDenied` with no provider call.
6. Reject: `get` returns `None`; `regenerate` of that asset creates version + 1, pending. `regenerate` while a pending version exists raises `Refused("already_pending")`. Approving a rejected version raises `Refused("not_pending")`.
7. Regenerating an approved asset: `get` keeps returning the old version until the new one is approved, then returns the new one.
8. Adding a plant of a new species, then `generate_missing`, generates exactly one new pending asset, `species:<key>`.
9. Cap n: generation stops with `stopped_at_cap` after n stored images; the next call raises `Refused("cap_reached")`; `usage().generated == n` and `usage().cost_usd == n × ART_IMAGE_COST_USD`.
10. Provider scripted to fail the check twice for a key: the key is in `report.failed`, it has no pending version, `usage().generated` is unchanged; one bad result followed by a good one gives one pending asset counted once.
11. After a style version bump, `get` still returns the approved version; `restyle` creates one pending version per approved key; `get` still returns the old one until approval.
12. `set_file_id` then `get` returns the file ID; `set_file_id(id, None)` clears it; unknown ID raises `NotFound`.
13. `get("banner:1")` and `get("species:Monstera")` raise `ValidationFailed`.
14. `disclosure()` equals `DISCLOSURE` and `disclosure(lang=uk)` equals `DISCLOSURE_TEXT[uk]` with `art_on` true and a key, `None` otherwise; `usage().portrait_available` is `False`.
15. `verify_store()` is ok after generation; after deleting a stored file it reports that asset as `missing`.
