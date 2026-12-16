# Bot framework

Code: `plantnurse.domain.bot_framework` (protocols, DTOs, the `Screen` base class, `BOT_COMMANDS`, the callback-size functions; T02 declares them, T04 fakes them). The framework itself is `plantnurse.bot` (T13): `bot/__init__.py`, `registry.py`, `container.py`, `storage.py`, `middlewares/**`, `ui/**`, `screens/**`.

Types used below come from: `domain.md` (IDs, enums, `Actor`, `STRANGER`, errors), `services.md` (`Plant`, `Room`, `Occurrence`, `Users` … `MessageMap`), `engine.md`, `nudges.md`, `care-advisor.md`, `light-weather.md`, `ai-routes.md`, `render.md`, `art.md`, the foundation (`Container`, `Clock`, `EventBus`, `StateHandle`: `app.md`; `Settings`, `DEFAULTS`: `config.md`) and aiogram 3.34 (`Router`, `CallbackData`, `Message`, `TelegramMethod`, `FSMContext`, `BaseStorage`).

How the bot package is put together: the boundary with the foundation, sub-package registration and the named slots, screens and views, the callback-data and start-payload grammars, the update pipeline (private chats, strangers, throttle), the helpers sub-packages import from the framework, what is stored where, and the test drain hook. Sub-packages (`flows` T22, `plants` T26, `nudges` T40, `chat` T44, `insights` T50) add features only through the slots below; none edits a framework file.

## 1. Boundary with the foundation

1. The foundation (T01, `app.md`) owns the aiogram `Bot` (built from the injected Telegram transport), the `Dispatcher`, the polling loop, the polling heartbeat, the 409 conflict handling and offline mode. The bot package never builds a `Bot` or `Dispatcher`, never starts or stops polling, and never touches heartbeats.
2. `plantnurse.bot.register(container)` only: installs the flow storage with `container.set_fsm_storage(SqliteStorage(...))` (`app.md`; callable during `register` only, §11), adds middlewares to `container.dispatcher` (§7), includes routers into `container.dispatcher` (§2), provides its objects on the container (§2 rule 6), subscribes to events, and registers one startup hook with `container.on_startup` (rule 3).
3. **Startup hook.** Unless `TELEGRAM_OFFLINE=1`: `setMyCommands` with `BOT_COMMANDS` for scope `BotCommandScopeAllPrivateChats`, and, when `MINIAPP_URL` is an https URL (`config.md`), `setChatMenuButton` with a `web_app` menu button "Open app" opening `MINIAPP_URL`. A failure of either call is logged (exception type only) and does not stop startup. With `TELEGRAM_OFFLINE=1` the hook makes no Telegram call.
4. The foundation starts polling with `allowed_updates=container.dispatcher.resolve_used_update_types()`, evaluated after every package's `register` has run (`app.md` §5), so the `my_chat_member` handler of §7.2 is included.
5. Every Telegram call the bot makes, from a handler, a subscriber or a scheduler job, goes through `TelegramOut` (§9.2), except `answerCallbackQuery` (§7.4) and the private-chat gate's group notice and `leaveChat` (§7.2).

## 2. Sub-packages and registration

```python
# plantnurse.bot
SUBPACKAGES: tuple[str, ...] = ("flows", "plants", "nudges", "chat", "insights")

def register(container: Container, *, subpackages: Sequence[str] | None = None) -> None: ...
```

| Package name | Module | Owner | Namespace letter |
|---|---|---|---|
| `core` | `plantnurse.bot` (framework, core screens) | T13 | `c` |
| `flows` | `plantnurse.bot.flows` | T22 | `f` |
| `plants` | `plantnurse.bot.plants` | T26 | `p` |
| `nudges` | `plantnurse.bot.nudges` | T40 | `n` |
| `chat` | `plantnurse.bot.chat` | T44 | `h` |
| `insights` | `plantnurse.bot.insights` | T50 | `i` |
| any other name (tests only) | any importable module | — | `t` |

1. Each sub-package module exports `def register_bot(ext: BotExtensions) -> None` (sync). T13 ships the five as stubs whose `register_bot` registers nothing.
2. `register` runs, in this order: create the `BotRegistry`; register the core's own entries through `registry.extensions("core")`; for each sub-package in `SUBPACKAGES` order, import `plantnurse.bot.<name>` and call `register_bot(registry.extensions(<name>))`; `registry.finalize()`; include routers into `container.dispatcher`: the core routers first, then every router in the `routers` slot in registration order, then the framework's fallback router last (§7.8).
3. `subpackages` overrides the tuple, for tests only. Each item is a package name from the table or a full module path; a full module path that is not one of the five registers under its module path as package name, with namespace letter `t`. A module without `register_bot` fails `register` with `ValidationFailed(field="subpackages", reason="no_register_bot")`; the log line names the module. Production never passes it.
4. A `ValidationFailed` from a slot or from `finalize` propagates out of `register`, so startup fails naming the slot.
5. Values read with `entries()` or `get()` inside `register_bot` may be incomplete (later packages have not registered yet). Read slots at render or call time. After `finalize` reads are always complete.
6. `register` provides on the container (key = the class): `BotRegistry`, `BotDrain`, `TelegramOut` and `AlbumCollector`. Sub-packages fetch them at call time with `ext.container.get(...)`. The bot package provides two protocols to other packages: `NudgeSink` (`nudges.md`), registered by `plantnurse.bot.nudges.register_bot` with `ext.container.provide(NudgeSink, sink)`, and `BotDrain` (below), registered by `register`.
7. Event subscriptions use `container.events.subscribe(EventType, name, handler)` (`events.md`, `app.md`) with subscriber names `bot.<package name>.<purpose>`. Every bot subscriber tolerates a repeated event.

## 3. Screens and views

All types in this section live in `plantnurse.domain.bot_framework`. `ButtonIntent` and `PlantsFilter` here, and `SendState` and `EditOutcome` (`plantnurse.bot.ui.out`, §9.2), are bot-local enums; no table stores them.

```python
P = TypeVar("P", bound="ScreenParams")

class ScreenParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

class Screen(ABC, Generic[P]):
    """Implementations subclass this. Not a protocol: no fake, no suite."""
    name: ClassVar[str]                        # unique, ^[a-z][a-z0-9_]{0,23}$
    code: ClassVar[str]                        # unique, ^[cfpnhit][a-z0-9]{1,3}$, first letter = the package's namespace letter
    params_model: ClassVar[type[ScreenParams]]
    admin_only: ClassVar[bool] = False

    @abstractmethod
    async def render(self, ctx: ScreenContext, params: P) -> View: ...

    async def on_open(self, ctx: ScreenContext, params: P) -> None:  # optional (§8 rule 13); the default does nothing
        return None

class ScreenRef(BaseModel):
    model_config = ConfigDict(frozen=True)
    name: str
    params: ScreenParams | None = None         # None: the screen's params_model() with defaults

@dataclass(frozen=True)
class ScreenContext:
    actor: Actor
    chat_id: int
    deps: BotDeps
    now: datetime          # aware UTC, from the clock when the update or call started
    today: date            # household-local date of now
    lang: Language         # the language of the member the screen is drawn for (i18n.md §3)

@dataclass(frozen=True)
class BotDeps:
    users: Users
    household: Household
    inventory: Inventory
    care: Care
    health: Health
    notes: Notes
    tasks: Tasks
    photos: Photos
    message_map: MessageMap
    engine: Engine
    decisions: DecisionStore
    nudge_store: NudgeStore
    care_advisor: CareAdvisor
    light: Light
    weather: Weather                   # includes geocoding
    intelligence: PlantIntelligence
    species: SpeciesKnowledge
    photo_comparison: PhotoComparison
    chat: Chat
    plant_router: PlantRouter          # the ai `Router` protocol (ai-routes.md), imported as PlantRouter to avoid aiogram's Router
    ledger: LedgerQueries
    translations: Translations         # i18n.md §5
    render: Render
    art: ArtLibrary
    events: EventBus                   # container.events (app.md)
    state: StateHandle                 # container.state_for("bot") (app.md)
    clock: Clock
    settings: Settings
```

```python
class ButtonIntent(StrEnum):
    main = "main"
    done = "done"
    destructive = "destructive"
    unavailable = "unavailable"
    neutral = "neutral"

class Button(BaseModel):
    model_config = ConfigDict(frozen=True)
    label: str                         # plain text, not HTML; non-empty
    intent: ButtonIntent = ButtonIntent.neutral
    callback_data: str | None = None   # at most 64 bytes UTF-8
    url: str | None = None
    web_app: str | None = None         # absolute https URL (§6.4)
    copy_text: str | None = None       # Bot API CopyTextButton text, 1-256 characters
    key: str | None = None             # unavailable buttons only: ^[a-z][a-z0-9_]{0,15}$
    reason: str | None = None          # unavailable buttons only: one-line plain-text reason

class PhotoRef(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    file_id: str | None = None         # a stored Telegram file ID
    data: bytes | None = None          # image bytes to upload
    filename: str = "image.png"
    remember: Callable[[str], Awaitable[None]] | None = None   # called once with the new file ID after uploading data

class View(BaseModel):
    model_config = ConfigDict(frozen=True)
    text: str                          # Telegram HTML; every user or model string inside went through esc()
    photo: PhotoRef | None = None      # set: a photo message whose caption is text
    rows: tuple[tuple[Button, ...], ...] = ()
    back: bool = True                  # navigation screens only: add Back when the back stack is non-empty

class PhotoBatch(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    chat_id: int
    media_group_id: str | None         # None: a single photo
    messages: tuple[Message, ...]      # aiogram messages, ascending message_id, 1-10 parts, each update once
    caption: str | None                # first non-empty caption among the parts

class BotCommandSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    command: str
    description: str

BOT_COMMANDS: tuple[BotCommandSpec, ...] = (
    BotCommandSpec(command="start", description="Open the menu"),
    BotCommandSpec(command="home", description="Home"),
    BotCommandSpec(command="today", description="What is due today"),
    BotCommandSpec(command="add", description="Add a plant"),
    BotCommandSpec(command="help", description="Help"),
)   # descriptions: starting wording; T50's scripts/set_bot_profile.py sets the same constant
```

Standard params (used by screens other packages open; a screen may define its own params model when nobody else opens it):

```python
class NoParams(ScreenParams): ...

class PlantParams(ScreenParams):
    plant_id: PlantId

class PagedPlantParams(ScreenParams):
    plant_id: PlantId
    page: int = 0

class RoomParams(ScreenParams):
    room_id: RoomId

class OccurrenceParams(ScreenParams):
    occurrence_id: OccurrenceId

class PlantsFilter(StrEnum):
    all = "all"
    attention = "attention"
    room = "room"

class PlantsListParams(ScreenParams):
    scope: PlantsFilter = PlantsFilter.all
    room_id: RoomId | None = None
    page: int = 0

class IntakeQuestionParams(ScreenParams):
    plant_id: PlantId
    fact: LazyFact
    occurrence_id: OccurrenceId | None = None   # set when opened from an intake_question occurrence

class CheckSoilParams(ScreenParams):
    plant_id: PlantId
    occurrence_id: OccurrenceId | None = None

class SoilWalkParams(ScreenParams):
    room_id: RoomId | None = None      # None: pick a room first
    page: int = 0

class TriageParams(ScreenParams):
    plant_id: PlantId | None = None    # None: the severity list
    photo_id: AttachmentId | None = None
```

Rules:

1. **Params fields** may be only: `int` (including ID NewTypes; values 0 to 2^53 − 1), `bool`, a `StrEnum`, `str` with `Field(max_length=n)` and values matching `^[A-Za-z0-9_-]*$`, or `X | None` of those. An `int` field is named `*_id`, `page` or `rev`. Anything else is refused at registration (§5).
2. **Button.** `intent=unavailable` requires `key` and `reason` and no action field (the framework sets the callback, §8.7). Every other button has exactly one of `callback_data`, `url`, `web_app`, `copy_text` and no `key` or `reason`. Violations raise `ValidationFailed(field="button", reason="action_fields")` when the model is built.
3. **PhotoRef.** Exactly one of `file_id` and `data`. After an upload of `data`, `TelegramOut` awaits `remember(file_id)` once; an exception from it is logged and ignored.
4. **View limits.** Each row holds 1 to 8 buttons; a keyboard holds at most 100 buttons including the framework's rows. `rendered_length(text)` is at most 4,096 without a photo and 1,024 with one. `TelegramOut` checks both before any request and raises `ValidationFailed(field="text" | "rows", reason="too_long")`; the navigator handles the caption case first (§8.5).
5. **Screens render, they do not act.** `render` reads through protocols and returns a `View`; it records nothing, sends nothing and makes no AI call. The navigator adds Back and the bottom row (§8). The one place a screen may record is the optional `on_open` (§8 rule 13): it writes only through protocols, tolerates a repeat, sends nothing and makes no AI call.
6. `BotDeps` is built once, on first use after `finalize`, by `plantnurse.bot.container.get_deps(container)` from `container.get(...)` of each protocol. A protocol missing from the container fails that build with the container's error naming it.

## 4. Screen names

Cross-package navigation is by name. The names, codes and params below are normative; the owner may add screens of its own (code within its namespace). A screen another package opens keeps the params shown.

| Name | Code | Owner | Params | Opened from |
|---|---|---|---|---|
| `home` | `ch` | core | `NoParams` | bottom row, `/home`, `/start` |
| `today` | `ct` | core | `TodayParams` (`page`, default 0; QA round 5) | bottom row, `/today`, Home |
| `plants` | `cp` | core | `PlantsListParams` | Home |
| `plant_card` | `cc` | core | `PlantParams` | everywhere |
| `rooms` | `cr` | core | `NoParams` | Home |
| `room` | `cm` | core | `RoomParams` | Rooms |
| `onboarding` | `fo` | flows | `NoParams` | `start_screen` |
| `room_setup` | `fr` | flows | `NoParams` | onboarding, Rooms ("Add room", admin) |
| `members` | `fm` | flows | `NoParams` | Settings |
| `my_nudges` | `fn` | flows | `NoParams` | Home menu |
| `settings` | `fs` | flows | `NoParams` | Home menu (admin) |
| `welcome_tour` | `fw` | flows | owner's | join |
| `add_plant` | `pa` | plants | `NoParams` | bottom row, `/add`, onboarding |
| `intake_question` | `pq` | plants | `IntakeQuestionParams` | plant card first open, care-message item |
| `check_soil` | `pk` | plants | `CheckSoilParams` | card action |
| `soil_walk` | `pw` | plants | `SoilWalkParams` | Today, room view, care message |
| `triage` | `pt` | plants | `TriageParams` | Home menu, action sheet "Found something", chat "Diagnose" |
| `log_care` | `pl` | plants | `PlantParams` | card action |
| `photos` | `pp` | plants | `PagedPlantParams` | card action |
| `edit_plant` | `pe` | plants | `PlantParams` | card action |
| `action_sheet` | `na` | nudges | `OccurrenceParams` | `task_sheet` (Today items) |
| `health_report` | `ir` | insights | `NoParams` | Home menu |
| `stats` | `is` | insights | `NoParams` | Home menu (admin) |
| `help` | `ih` | insights | `NoParams` | Home menu, `/help` |
| `light` | `il` | insights | `PlantParams` | card action |
| `history` | `iy` | insights | `PagedPlantParams` | card action |
| `art_settings` | `ia` | insights | `NoParams` | `settings_sections` |

A name or code, once released, keeps its meaning: old buttons stay in chats.

**Intake answers** (`intake_question`, T26). An answer goes through the method that owns the fact, passing `occurrence_id=params.occurrence_id`: `Inventory.set_spot`, `Inventory.set_height`, `Inventory.update_facts`, `Care.log_intake_watering` for `last_watering`, and `Inventory.set_fact_state(..., unknown)` for "I don't know" (`services.md`). That call resolves the occurrence in its own transaction. "Not now" with an `occurrence_id` calls `Tasks.complete` with `not_now`, the only response it accepts for `intake_question` (`care-rules.md` §8); without one it calls `Inventory.set_fact_state(..., skipped)`.

## Protocol: BotExtensions

The per-package registration view passed to `register_bot`. All views of one registry share its entries.

```python
E = TypeVar("E")

class Slot(Protocol[E]):
    def add(self, entry: E) -> None: ...
    def entries(self) -> tuple[E, ...]: ...     # every package's entries, ordered per rule 3

class SingleSlot(Protocol[E]):
    def set(self, entry: E) -> None: ...
    def get(self) -> E | None: ...

class BotExtensions(Protocol):
    @property
    def package(self) -> str: ...
    @property
    def container(self) -> Container: ...
    @property
    def routers(self) -> Slot[Router]: ...                              # aiogram Router
    @property
    def callbacks(self) -> Slot[type[CallbackData]]: ...                # the callback-prefix registry (§5)
    @property
    def screens(self) -> Slot[Screen[Any]]: ...
    @property
    def home_menu(self) -> Slot[HomeMenuEntry]: ...
    @property
    def home_checklist(self) -> Slot[ChecklistEntry]: ...
    @property
    def card_actions(self) -> Slot[CardAction]: ...
    @property
    def card_lines(self) -> Slot[CardLinesEntry]: ...
    @property
    def card_image(self) -> SingleSlot[CardImageProvider]: ...
    @property
    def room_actions(self) -> Slot[RoomAction]: ...
    @property
    def today_annotations(self) -> Slot[TodayAnnotationsEntry]: ...
    @property
    def today_actions(self) -> Slot[TodayAction]: ...
    @property
    def task_sheet(self) -> SingleSlot[str]: ...                        # a screen name
    @property
    def start_payload(self) -> Slot[StartPayloadEntry]: ...
    @property
    def start_screen(self) -> SingleSlot[StartScreenResolver]: ...
    @property
    def text_fallbacks(self) -> Slot[TextFallbackEntry]: ...
    @property
    def photo_fallbacks(self) -> Slot[PhotoFallbackEntry]: ...
    @property
    def care_message_lines(self) -> Slot[CareMessageLinesEntry]: ...
    @property
    def settings_sections(self) -> Slot[SettingsSection]: ...
```

`Slot` and `SingleSlot` belong to this protocol; they get no fake or suite of their own.

```python
CardImageProvider = Callable[[ScreenContext, Plant], Awaitable[PhotoRef | None]]
StartScreenResolver = Callable[[ScreenContext], Awaitable[ScreenRef | None]]

class HomeMenuEntry(BaseModel):
    model_config = ConfigDict(frozen=True)
    key: str
    label: str
    screen: str
    order: int
    admin_only: bool = False

class ChecklistEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    order: int
    lines: Callable[[ScreenContext], Awaitable[tuple[str, ...]]]           # HTML lines, may be empty

class CardAction(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    label: str
    order: int
    intent: ButtonIntent = ButtonIntent.neutral
    visible: Callable[[ScreenContext, Plant], bool] | None = None           # None: every member
    screen: str | None = None                                               # opened with PlantParams(plant_id=plant.id)
    callback: Callable[[Plant], str] | None = None                          # packed data of the package's own factory

class CardLinesEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    order: int
    lines: Callable[[ScreenContext, Plant], Awaitable[tuple[str, ...]]]

class RoomAction(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    label: str
    order: int
    intent: ButtonIntent = ButtonIntent.neutral
    visible: Callable[[ScreenContext, Room], bool] | None = None
    screen: str | None = None                                               # opened with RoomParams(room_id=room.id)
    callback: Callable[[Room], str] | None = None

class TodayAnnotationsEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    order: int
    annotate: Callable[[ScreenContext, tuple[Occurrence, ...]], Awaitable[Mapping[OccurrenceId, str]]]
        # plain text, not HTML: the Today screen escapes each line

class TodayAction(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    label: str
    order: int
    intent: ButtonIntent = ButtonIntent.neutral
    visible: Callable[[ScreenContext], bool] | None = None
    screen: str | None = None                                               # opened with its default params
    callback: Callable[[], str] | None = None

class StartPayloadEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    prefix: str                                                             # ^[a-z]{1,8}_$
    handler: Callable[..., Awaitable[None]]                                 # handler(message, *, start_arg: str, **data)

class TextFallbackEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    priority: int                                                           # 0-1000, lower runs first
    handle: Callable[..., Awaitable[bool]]                                  # handle(message, **data) -> handled

class PhotoFallbackEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    priority: int
    handle: Callable[..., Awaitable[bool]]                                  # handle(batch: PhotoBatch, **data) -> handled

class CareMessageLinesEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    order: int
    line: Callable[[ScreenContext], Awaitable[str | None]]                  # at most one HTML line

class SettingsSection(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)
    key: str
    label: str
    order: int
    screen: str
    admin_only: bool = True
    visible: Callable[[ScreenContext], bool] | None = None                  # e.g. Art only when Settings.has_meta_key
```

Rules:

1. **Errors.** Every refusal below is `ValidationFailed(field=<slot name>, reason=<code>)`, where the code is a fixed snake_case name for the rule broken (for example `duplicate_key`, `bad_key`, `callback_too_long`, `after_finalize`), listed in the bot constants module, raised by `add` or `set`; a refused entry is not stored and earlier entries are unchanged. Slot names are the property names above.
2. **Keys.** `key` matches `^[a-z][a-z0-9_]{0,31}$` and is unique within its slot across all packages. Uniqueness also holds for: `Screen.name` and `Screen.code` (`screens`), `StartPayloadEntry.prefix` (`start_payload`), the prefix of a `CallbackData` class (`callbacks`), and the identity of a `Router` object (`routers`).
3. **Order of `entries()`.** `routers`, `callbacks`, `screens` and `start_payload`: registration sequence. Slots with `order`: ascending `order`, ties by registration sequence. `text_fallbacks` and `photo_fallbacks`: ascending `priority`, ties by registration sequence. Registration sequence is global across packages (core, then `SUBPACKAGES` order, then call order within a package).
4. **Single slots** (`card_image`, `task_sheet`, `start_screen`): `get()` is `None` until set; a second `set` from any package is refused.
5. **Actions** (`card_actions`, `room_actions`, `today_actions`): exactly one of `screen` and `callback`; `intent` is not `unavailable` (a hidden action uses `visible`).
6. **Namespaces.** A screen code and a callback prefix start with the namespace letter of the view's `package` (§2 table). The core view may also not add the reserved core prefixes (rule 7 of §5): they exist from the registry's creation.
7. **Screens** are checked when added: `name` and `code` grammar (§3), `params_model` a subclass of `ScreenParams` obeying §3 rule 1, and `max_screen_callback_bytes(code, params_model) <= 64` (§5).
8. **Callbacks** are checked when added: prefix grammar `^[cfpnhit][a-z0-9]{1,3}$`, field rules of §5, and `max_callback_bytes(factory) <= 64`.
9. **Slot meanings** (rendering by the core screens of §10 unless said otherwise):
   - `routers`: included in `container.dispatcher` after the core routers, in registration order.
   - `screens`: navigable by name (§8, §9.3).
   - `home_menu`: one Home button per entry visible to the actor (`admin_only` entries only for the admin), ordered; the core registers `today` (order 10), `plants` (20), `rooms` (30). Suggested orders (starting values): `add_plant` 40, `triage` 50, `health_report` 60, `my_nudges` 70, `settings` 80, `stats` 85, `help` 90. "Open app" is not an entry; the core adds it last.
   - `home_checklist`: each provider's lines on Home, in order (setup still missing, facts to add, "Report ready" badge).
   - `card_actions`: plant-card buttons, in order, each shown when `visible(ctx, plant)` is true. A `screen` action opens its screen with that screen's own params model, `params_model.model_validate({"plant_id": plant_id})` (`room_id` for `room_actions`, `occurrence_id` for `task_sheet`). An archived plant's card shows no Log care and no Ask (owner confirmed 2026-12-15, QA round 3 fixes), and no Check soil and no Diagnose (QA round 5, 2026-12-16), and no Second opinion (QA round 6, 2026-12-16).
   - `card_lines`: HTML lines on the plant card after the core content and before the buttons, in order (standing risks).
   - `card_image`: when set and it returns a `PhotoRef`, the card's photo; otherwise the latest photo attachment; otherwise no photo.
   - `room_actions`: room-view buttons, in order.
   - `today_annotations`: called once per Today render with the shown occurrences; each returned line is shown under its occurrence, providers in order ("Anna is on it", "done by Sam"). Occurrence IDs not shown are ignored.
   - `today_actions`: buttons at the foot of Today, in order.
   - `task_sheet`: a screen name; when set, a Today item opens it with `OccurrenceParams`; when empty, the item opens `plant_card`.
   - `start_payload`: §6.
   - `start_screen`: resolver for plain `/start`; `None`, an empty slot, or a resolver error opens `home`.
   - `text_fallbacks`, `photo_fallbacks`: §7.8.
   - `care_message_lines`: read by the nudges sub-package (T40), which renders each non-`None` line under the weather line of a member's care message, in order, with `ctx.actor` = that member and `ctx.today` = the message's household date. A provider makes no AI call, returns the same line for the same member and date all day (pages are sized once, `nudges.md`), and returns at most `CARE_LINE_MAX_UNITS` UTF-16 units; a longer line is dropped and logged. The monthly health-report line is part of the nudge content (`nudges.md`, T37); no package adds it here.
   - `settings_sections`: read by the `settings` screen (T22), which lists one button per section visible to the actor (`admin_only` and `visible`), in order, each opening `screen`. T22 registers its own sections (City, Times, Care days, Quiet-week note, Pl@ntNet, Members) through this slot too; T50 adds Art and Spend threshold. The Art section (`art_settings`) holds the household Art on/off switch (`Household.update_settings` with `art_on`, admin) and the art library; it is visible only when `Settings.has_meta_key`.
10. **Providers fail soft.** A provider or visibility test that raises is logged (package, slot, key, exception type) and contributes nothing; the screen still renders. Handlers (`start_payload`, fallbacks) are not soft: their exceptions go to the error boundary.
11. Provided by T13 (`plantnurse.bot.registry`); fake `FakeBotExtensions` (T04). Consumers: every sub-package's `register_bot`.

## Protocol: BotRegistry

The whole registry: creates the per-package views and validates the result.

```python
class BotRegistry(Protocol):
    def extensions(self, package: str) -> BotExtensions: ...
    def finalize(self) -> None: ...
    @property
    def finalized(self) -> bool: ...
    def screen(self, name: str) -> Screen[Any] | None: ...
    def screen_by_code(self, code: str) -> Screen[Any] | None: ...
```

Rules:

1. `extensions(package)` returns a view whose `package` is `package` and whose namespace letter follows §2 (unknown names: `t`). Calling it twice for one package returns views on the same entries.
2. A new registry already holds the reserved core callback prefixes `cgo`, `cbk`, `cun`, `cnp`; adding any of them is refused.
3. `finalize()` checks, in this order, and raises `ValidationFailed(field=<slot>, reason=...)` on the first failure:
   - every screen named in `home_menu`, `card_actions`, `room_actions`, `today_actions`, `settings_sections` and `task_sheet` is registered;
   - a `card_actions` screen's params model has `plant_id` as its only required field; a `room_actions` screen's, `room_id`; the `task_sheet` screen's, `occurrence_id`; a `home_menu`, `today_actions` or `settings_sections` screen's params have no required field.
4. After `finalize` succeeds, `finalized` is true; every `add` and `set` on any view, `extensions(...)` and a second `finalize()` raise `ValidationFailed(field="registry", reason="after_finalize")`; reads keep working.
5. `screen(name)` and `screen_by_code(code)` return the registered screen or `None`.
6. Provided by T13 on the container (`container.get(BotRegistry)`); fake `FakeBotRegistry` (T04), whose views are `FakeBotExtensions`. Consumers: `plantnurse.bot.register`, the navigator, `screen_callback`, tests.

## 5. Callback data

1. **Wire form.** aiogram `CallbackData` packing with separator `:`: `<prefix>:<v1>:<v2>...`, fields in declaration order. `int` as decimal, `bool` as `1` or `0`, `StrEnum` by value, `None` as the empty string, `str` as is. Every `callback_data` the bot sends is the `.pack()` of a registered factory or a core form of rule 7.
2. **Size.** At most 64 bytes. Checked at registration on the worst case and again by the `Button` model on every value.

   ```python
   def max_callback_bytes(factory: type[CallbackData]) -> int: ...
   def max_screen_callback_bytes(code: str, params_model: type[ScreenParams]) -> int: ...
   ```

   Both are sync, pure, in `plantnurse.domain.bot_framework`. Worst case: `len(prefix)` (for screens: `len("cgo:") + len(code)`) plus, per field, 1 for the separator and: `int` 16 (2^53 − 1 has 16 digits); `bool` 1; `StrEnum` the longest value in bytes; `str` its `max_length`; `X | None` as `X`. A field of any other type, a `str` without `max_length`, or an `int` field not named `*_id`, `page` or `rev` raises `ValidationFailed(field=<field name>, reason=...)`.
3. **Identifiers only.** Payloads carry IDs (plant, room, occurrence, nudge, nudge page, photo, suggestion, member, invite), page numbers, enum codes and the revision of rule 4. Never a position in a list, a name, user text or model text. Item numbers ("[3]") are labels only; the button carries the occurrence ID.
4. **Revision on completion.** A callback whose handler completes an occurrence, or records care or a reading against one, carries `occurrence_id` and `rev`: the plant's `care_state_revision` the message showed. The handler passes `rev` as `seen_care_revision` to `Engine.can_complete` and `Tasks.complete` (`services.md`, `engine.md`), and passes `operation_id = f"tg:{chat_id}:{message_id}:{occurrence_id}:{rev}"` to the write. When one message carries several different writes for the same occurrence and revision (a nudge or action sheet: Watered, "Not yet" at a reading level, the override buttons), the ID takes a suffix naming the button's write and its variant, `:<action>[:<variant>...]` (characters of `OperationId` only), so each button records once. When the result is longer than 64 characters it becomes `"tgh:" + sha256(full form).hexdigest()[:60]`. Either way a valid `OperationId` (`domain.md`). A repeated or replayed tap, also one after an undo, therefore returns the first result and records nothing new.
5. **Prefixes.** 2 to 4 characters, `^[cfpnhit][a-z0-9]{1,3}$`, first letter the owning package's namespace letter, unique in the bot. A prefix and its field list, once released, never change meaning; a changed payload gets a new prefix.
6. Sub-package handlers never call `CallbackQuery.answer()` (§7.4).
7. **Core forms.**

   | Data | Meaning |
   |---|---|
   | `cgo:<code>[:<v>...]` | open the screen with that code; values are its params fields in declaration order; trailing fields equal to their defaults are omitted; built only by `screen_callback` (§9.3) |
   | `cbk` | back one entry on the back stack; `home` when the stack is empty |
   | `cun:<key>` | an unavailable button with `TG_BUTTON_STYLES` off (§8.7) |
   | `cnp` | no-op (the page indicator) |

8. **Stale or unknown data.** Data whose prefix no factory knows, that fails to parse, or a `cgo` code no screen has: the core fallback redraws the live screen with `STALE_BUTTON_LINE` (in `ENV` `dev` or `test` an unknown `cgo` code raises `NotFound(entity="screen", id=code)` instead).

## 6. Start payloads and deep links

1. **Plain `/start`** from a member clears the member's flow state (§7.7) and opens the screen the `start_screen` resolver returns, or `home`.
2. **`/start <payload>`.** A payload matching `^[A-Za-z0-9_-]{1,64}$` whose start equals a registered prefix goes to that entry's handler, whatever the sender's membership (strangers included), with `start_arg = payload[len(prefix):]`. A payload matching no prefix is plain `/start` for a member and gets the stranger refusal (§7.5) for a stranger. Logs carry the matched prefix only, never the payload (it holds an invite secret).
3. **Registered payloads.** `inv_` (T22): `"inv_" + code`, the invite code from `Users.create_invite` (32 characters, base64url of 24 random bytes), 36 characters in all. The link is `https://t.me/<TELEGRAM_BOT_USERNAME>?start=inv_<code>`, built by `start_link` (§9.9). No other payload exists.
4. **Mini App.** The bot's buttons into the Mini App are `web_app` buttons: `MINIAPP_URL` (Home "Open app", care messages), `MINIAPP_URL + "plants/<plant_id>"` (plant card), `MINIAPP_URL + "rooms/<room_id>"` (room view), built by §9.9. They carry no `start_param`. `plant_<id>` and `room_<id>` are Mini App `start_param` values only (`web-api.md`), never `/start` payloads; the bot builds no `startapp` links. When `MINIAPP_URL` is not an https URL no `web_app` button is shown (`config.md`).
5. A start handler for a stranger works without the navigator (it refuses strangers, §8.9) and stores nothing unless it admits the sender; after `Users.redeem_invite` it takes the new actor from `Users.resolve` and continues with `nav.with_actor(actor)`.

## 7. Update pipeline

1. **Middleware order** on `container.dispatcher.update` (outer), outermost first: (1) error boundary and in-flight tracking for `BotDrain`; (2) private-chat gate; (3) incoming message recording (`TelegramOut.observe`); (4) answer the callback; (5) throttle and per-member text queue; (6) actor resolution and stranger refusal; (6b) stale callback data: a numeric part above `MAX_ID` redraws with the stale-button line and logs no error (QA round 5, 2026-12-16); (7) handler data injection.
2. **Private chats only.** An update whose chat is not of type `private` reaches no handler and causes no Telegram call, except: a `my_chat_member` update showing the bot's new status as `member` or `administrator` in a `group` or `supergroup` causes exactly one `sendMessage` of `GROUP_NOTICE` (no keyboard) to that chat followed by one `leaveChat`; in a `channel`, only `leaveChat`. At most once per chat per process (a repeated update does nothing more). These are the only calls to a non-private chat; `TelegramOut` refuses any chat ID that is not positive with `ValidationFailed(field="chat_id", reason="not_private")`.
3. **Incoming recording.** Every incoming private message's `message_id` is passed to `TelegramOut.observe` before any handler, so a later navigation knows the screen is no longer the latest message. Nothing is persisted for a stranger: `observe` keeps the ID in process memory, and `TelegramOut` writes a chat's `out` record (§11) only after an update in that chat has resolved to a member (layer 6).
4. **Answer first.** Every callback query gets `answerCallbackQuery` (no text) before anything below it runs, including for strangers and for throttled taps. The error boundary answers it if an exception came first. Nothing else answers a callback.
5. **Throttle**, keyed by Telegram user ID, times on the injected clock:
   - A callback acts only if at least `DEFAULTS.callback_throttle` (1 s) passed since that user's last acting callback; otherwise the update ends (already answered).
   - Text messages (including commands) are queued per user and handled one at a time in arrival order; none is dropped.
   - Photos, documents and every update carrying a `media_group_id` skip both rules.
6. **Actor resolution.** `Users.resolve(telegram_user_id)`. Kind `none` (a stranger or a removed member): if the update is `/start` with a payload matching a registered prefix, it continues to that handler (§6.2) with `actor=STRANGER`; otherwise the user gets `STRANGER_REFUSAL` (sent with `persist=False`, §9.2) once per household-local day (remembered in process memory only), and the update ends: no handler, no state written, no AI call, no row changed. Logs for a stranger carry the update type and update ID only.
7. **Commands** (`/start`, `/home`, `/today`, `/add`, `/help`) are handled by the core router, which is included first. Each clears the member's flow state (aiogram state and data, destiny `default`) and opens: `/start` §6.1; `/home` `home`; `/today` `today`; `/add` `add_plant`; `/help` `help`. A target screen that is not registered opens `home` with `UNAVAILABLE_LINE`.
8. **Fallbacks** (the framework's last router):
   - Text with no flow state: `text_fallbacks` in order until one returns `True`; none: open `home`.
   - Photo or document-photo with no flow state: the framework collects the album (§9.7) and calls `photo_fallbacks` in order with the `PhotoBatch`, once per album, until one returns `True`; none: redraw the live screen with `PHOTO_POINTER_LINE` and the `add_plant` button (or unavailable).
   - Text or photo while a flow state is set and no flow handler took it: redraw the live screen with `FLOW_HINT_LINE`.
9. **Handler data.** Handlers in registered routers, fallbacks and start handlers receive these keyword arguments (declare the ones used):

   | Name | Type |
   |---|---|
   | `actor` | `Actor` |
   | `ctx` | `ScreenContext` |
   | `deps` | `BotDeps` |
   | `nav` | `plantnurse.bot.ui.nav.Navigator` |
   | `out` | `plantnurse.bot.ui.out.TelegramOut` |
   | `albums` | `plantnurse.bot.ui.albums.AlbumCollector` |
   | `state` | aiogram `FSMContext` (destiny `default`) |
   | `start_arg` | `str` (start handlers only) |

10. **Error boundary.** Catches every exception from the layers and handlers inside it. Logs update type, update ID, chat ID, user ID (not for strangers), the exception type, and for callbacks the prefix only, through `plantnurse.logging.update_fields`; never message text, captions, callback values or payloads. Then: `PermissionDenied` redraws the live screen with `PERMISSION_LINE`; `NotFound` with `GONE_LINE`; anything else with `ERROR_LINE`. Without a live screen the line is sent as a plain message (not recorded in MessageMap). The exception does not propagate to the dispatcher.

## 8. Navigation rules

1. **One live screen per private chat.** The screen record (§11) holds the live screen's message ID, whether it is a photo, its send time, the current `ScreenRef` and the back stack.
2. **Edit or send.** When the live screen's message ID equals `TelegramOut.latest_message_id(chat)` (nothing from anyone after it), it is edited in place: text to text by `editMessageText`; text to photo and photo to photo by `editMessageMedia`. Otherwise, and always for photo to text, a new screen message is sent first and the old one is then retired.
3. **Retire.** Delete the old screen if it was sent less than `DEFAULTS.nav_screen_delete_under` (47 h) ago by the clock; otherwise, or if deletion fails, edit it to `SCREEN_STUB` (caption, for a photo) with no keyboard. Exactly one live screen remains.
4. Edit outcomes: "message is not modified" is success (no new message); "message to edit not found" sends exactly one new screen and retires nothing.
5. A photo view whose caption exceeds 1,024 UTF-16 units is shown as a text screen without the photo.
6. **Chrome.** To every screen view the navigator appends, in this order: a row with one Back button (`cbk`) when `view.back` is true and the back stack is non-empty; then the bottom row Home (`cgo:ch`), Today (`cgo:ct`), Add plant (`cgo:pa`, or unavailable with key `add_plant` and reason `UNAVAILABLE_LINE` while `add_plant` is not registered). The bottom row is the last row of every screen, Home included. No reply keyboard or `ForceReply` is ever sent, on any message.
7. **Unavailable buttons.** Label prefixed with `LOCK_MARK` (unless it already starts with it) in both flag states. With `TG_BUTTON_STYLES` off: callback `cun:<key>`; a tap on it on the live screen re-renders the current screen and shows that button's `reason` as the notice; on any other message it does nothing. With it on: `disabled=DisabledButton()` and no callback data (in Bot API 10.5 `disabled` is the button's one action field), so a tap does nothing and the `reason` is not shown.
8. **Back stack.** `open` pushes the current `ScreenRef` (at most `BACK_STACK_MAX` = 10 entries, oldest dropped) unless the target has the same name as the current screen (paging, filters, refresh replace it). Opening `home` empties the stack. `cbk` pops one entry.
9. **Access.** Opening an `admin_only` screen as a helper opens `home` with `PERMISSION_LINE` and calls no service. A navigator whose actor is of kind `none` raises `PermissionDenied` on every method, so nothing is stored for a stranger. Admin-only entries and actions are hidden from helpers; services still refuse them.
10. **Unknown screen names** in `open`: `NotFound(entity="screen", id=name)` in `ENV` `dev` and `test`; in production, logged and `home` opens.
11. **Notices.** A notice is one line of plain text shown above the screen text, escaped by the navigator, gone on the next render.
12. **Pushed messages** (care messages, alerts, diagnosis cards, chat answers) are not screens: no chrome, no screen record. A `cgo` button on one opens the screen as the live screen by rules 2 and 3.
13. **On open.** `open` awaits the target screen's `on_open(ctx, params)` once, before its render, when the target's name differs from the current screen's; `home` does the same unless Home is current. Paging, filters and `refresh` (same name), `back`, and a re-send after a failed edit never call it. Use it for "seen" markers such as a report badge; an exception from it follows the same path as one from `render`. A screen class with `reopen_arrives = True` also gets `on_open` when it is opened while already current (Add plant: its 🌱 button starts a new one), and a `Redirect` returned from an arrival's `on_open` or render gives the redirect target its own `on_open` (final QA round 2026-12-13).

## 9. Framework helpers

Sub-packages import these from the framework (real code, T13). Signatures are normative; `async` only where shown.

### 9.1 Text (`plantnurse.bot.ui.text`)

```python
MESSAGE_LIMIT: Final = 4096
CAPTION_LIMIT: Final = 1024
def esc(value: object) -> str: ...            # html.escape(str(value), quote=True)
def rendered_length(html: str) -> int: ...
```

- `esc` is the only escape: every user-supplied or model-written string, every name, goes through it before entering HTML.
- `rendered_length`: UTF-16 code units of the text after Telegram HTML parsing. Tags count 0; `&amp;`, `&lt;`, `&gt;`, `&quot;` and numeric references count as the character they stand for; a character outside the Basic Multilingual Plane counts 2. `rendered_length("&amp;") == 1`, `rendered_length("<b></b>") == 0`, `rendered_length("🌿") == 2`, 2,048 × "🌿" == 4,096. Every send path checks it (§3 rule 4).

### 9.2 TelegramOut and the render queue (`plantnurse.bot.ui.out`)

```python
class SendState(StrEnum):
    sent = "sent"
    uncertain = "uncertain"       # request written, no answer within DEFAULTS.delivery_timeout
    failed = "failed"

class SendResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    state: SendState
    message_id: int | None = None
    error: str | None = None      # "forbidden" (bot blocked), "chat_not_found", "bad_request", "too_long", "network", "retry_after"; never message text

class EditOutcome(StrEnum):
    edited = "edited"
    not_modified = "not_modified"
    not_found = "not_found"
    too_long = "too_long"         # Telegram rejected the length
    forbidden = "forbidden"
    superseded = "superseded"     # a later edit of the same message replaced this one before it was sent
    failed = "failed"

class SentRecord(BaseModel):
    model_config = ConfigDict(frozen=True)
    message_id: int
    sent_at: datetime
    photo: bool

class TelegramOut:
    async def send(self, chat_id: int, view: View, *, reply_to: int | None = None, retry_after: bool = True,
                   persist: bool = True, silent: bool = False) -> SendResult: ...
    def edit(self, chat_id: int, message_id: int, view: View, *, was_photo: bool | None = None) -> asyncio.Future[EditOutcome]: ...
    async def delete(self, chat_id: int, message_id: int) -> bool: ...
    async def chat_action(self, chat_id: int, action: Literal["typing", "upload_photo"]) -> None: ...
    async def call(self, chat_id: int, method: TelegramMethod[T], *, retry_after: bool = True,
                   timed: bool = False) -> T: ...
    async def observe(self, chat_id: int, message_id: int) -> None: ...
    async def latest_message_id(self, chat_id: int) -> int | None: ...
    async def keyboard_messages(self, chat_id: int) -> tuple[SentRecord, ...]: ...
```

1. One FIFO queue per chat; operations of one chat run in the order queued; chats run independently.
2. **Coalescing (leading edge).** When no edit of that message was sent within the last `DEFAULTS.render_coalesce` (1 s), an edit is sent at once. An edit that arrives inside the window waits until the window closes; a later edit of the same message replaces the pending content, and the replaced edit's future resolves `superseded`. Ten edits of one message within the window produce at most two `editMessageText` calls: the first view and the last. Every wait in the bot (coalescing, retry-after, album wait, working-state repeats) uses the injected clock's `sleep_until` (`app.md`), so a `ManualClock` drives it in tests.
3. **Retry-after.** On `TelegramRetryAfter` the chat's queue pauses for `retry_after` seconds (injected clock) and retries the same operation, at most `RETRY_AFTER_MAX_ATTEMPTS` times, then fails it; other chats keep going. A `send` with `retry_after=False` is not retried: a 429 ends it at once with `SendResult(state=uncertain, error="retry_after")`, and the chat's queue still pauses for the operations after it.
4. **Timeouts.** A send with no answer within `DEFAULTS.delivery_timeout` (10 s) is `SendState.uncertain`, never `failed`. `TelegramOut` never retries a send.
5. **Errors.** A blocked bot (`TelegramForbiddenError`) is `failed` / `forbidden`; "chat not found" is `failed` / `chat_not_found`. "Message is not modified" is `not_modified`; "message to edit not found" is `not_found`; "message is too long" is `too_long`. `send` and `edit` never raise for Telegram errors; they raise only `ValidationFailed` before any request (§3 rule 4, §7.2).
6. **Rendering a View.** `parse_mode="HTML"` and link previews disabled on every request. `rows` become an inline keyboard only (§8.6). Button intents map per §12. `view.back` is ignored (chrome is the navigator's). `edit` on a photo message with `view.photo` unset edits the caption and keeps the photo; with `view.photo` set it uses `editMessageMedia`. A message `TelegramOut` has no record of is edited as text. `send(..., silent=True)` sets `disable_notification` on the request (owner decision 2026-12-15, QA round 3 choices).
7. **Records** (persisted, §11): per chat, the highest message ID seen (incoming via `observe` and its own sends) and every sent message that carries an inline keyboard (`SentRecord`), kept `KEYBOARD_RECORD_DAYS` (30) days and at most `KEYBOARD_RECORD_MAX` (500) per chat, oldest dropped. An edit that removes the keyboard, or a delete, drops the record. T22 stubs a removed member's messages from `keyboard_messages`. A `send` with `persist=False` writes no record (the stranger refusal, §7.6); nothing about a stranger's chat is persisted (§7.3).
8. `call` sends any aiogram method object for that chat through the same queue with the same retry-after handling (used for `sendMessageDraft`, `sendRichMessage` and the like); Telegram exceptions propagate to the caller; a `Message` result is recorded like a send. With `retry_after=False` a 429 is not retried: `TelegramRetryAfter` propagates at once and the chat's queue still pauses for the operations after it. With `timed=True` a call with no answer within `DEFAULTS.delivery_timeout` raises `TelegramNetworkError`. Together they make `call` behave like `send(retry_after=False)`; the caller treats either error as uncertain (rule 4).
9. **Photos.** A `PhotoRef` with `file_id` is sent by file ID; with `data` it is uploaded and `remember(file_id)` awaited once (§3 rule 3).
10. **Stored images.** A `RenderResult` (`render.md`) or an `ArtImage` (`art.md`) is sent as a `PhotoRef` with its `telegram_file_id` when set; otherwise with `data` read from its `path` and `remember` calling `Render.set_file_id(key, file_id)` or `ArtLibrary.set_file_id(asset_id, file_id)`. When Telegram rejects a stored file ID, the sender calls `Render.forget_file_id(key)` or `ArtLibrary.set_file_id(asset_id, None)` and sends again with `data`.

### 9.3 Navigator (`plantnurse.bot.ui.nav`)

```python
class Navigator:
    @property
    def actor(self) -> Actor: ...
    def with_actor(self, actor: Actor) -> "Navigator": ...
    def has_screen(self, name: str) -> bool: ...
    async def open(self, name: str, params: ScreenParams | None = None, *, notice: str | None = None,
                   replace: bool = False) -> None: ...   # replace: take the current screen's place instead of stacking
    async def refresh(self, *, notice: str | None = None) -> None: ...
    async def back(self, *, notice: str | None = None) -> None: ...
    async def home(self, *, notice: str | None = None) -> None: ...
    async def current(self) -> ScreenRef | None: ...
    def working(self, action: Literal["typing", "upload_photo"] = "typing") -> AbstractAsyncContextManager[None]: ...

def screen_callback(registry: BotRegistry, name: str, params: ScreenParams | None = None) -> str: ...
def screen_button(registry: BotRegistry, label: str, name: str, params: ScreenParams | None = None,
                  *, intent: ButtonIntent = ButtonIntent.neutral) -> Button: ...
```

Behaviour: §8. `screen_callback` raises `NotFound(entity="screen", id=name)` for an unregistered name and `ValidationFailed` when `params` is not an instance of that screen's `params_model`. Outside a handler (subscribers, the nudge sink) the registry comes from `container.get(BotRegistry)`.

### 9.4 Paging (`plantnurse.bot.ui.paging`)

```python
PER_PAGE: Final = 8

@dataclass(frozen=True)
class Page(Generic[T]):
    items: tuple[T, ...]
    page: int          # 0-based, clamped to [0, pages - 1]
    pages: int         # at least 1; an empty list is one empty page
    total: int

def paginate(items: Sequence[T], page: int, per_page: int = PER_PAGE) -> Page[T]: ...
def page_row(page: Page[Any], to_page: Callable[[int], str]) -> tuple[Button, ...]: ...
```

`page_row` returns no buttons when `pages == 1`; otherwise Previous (absent on the first page), the indicator `"<page+1>/<pages>"` (`cnp`), Next (absent on the last page). `to_page(n)` gives the callback data for page `n` (a `cgo` with the `page` param, or the package's own factory with a `page` field).

### 9.5 Theme (`plantnurse.bot.ui.theme`)

`STATUS_MARK: Mapping[PlantStatus, str]`; `NEW_MARK`, `CALIBRATING_MARK`, `ARCHIVED_MARK`; `LIGHT_MARK: Mapping[LightBand, str]`, `SCORCH_MARK`; `TASK_MARK: Mapping[TaskKind, str]` (every kind mapped; a test asserts it); `LOCK_MARK`; `def fmt_date(d: date) -> str` ("Tue 1 Dec"); `def fmt_time(at: datetime, tz: str) -> str` ("07:55", household zone). The emoji are T13's choice; T50 may change them.

### 9.6 Working state (`plantnurse.bot.ui.working`)

```python
def working(out: TelegramOut, chat_id: int, *, action: Literal["typing", "upload_photo"] = "typing",
            message_id: int | None = None, view: View | None = None) -> AbstractAsyncContextManager[None]: ...
```

On entry, if `message_id` and `view` are given, edits that message to `view` with `WORKING_LINE` appended to its text; then sends `action` at once and again every `WORKING_ACTION_INTERVAL_S` (4 s, injected clock) until the block exits, whatever the exit. It never redraws on exit (the caller shows the result). `Navigator.working` is the same for the live screen. Used for identification, diagnosis, second opinion, photo comparison, profile regeneration and chat.

**Slow renders.** When a screen's `render` has not returned within `WORKING_AFTER_S` (2 s, `plantnurse.bot.ui.constants`), the navigator shows `WORKING_LINE` on the live screen through the render queue and repeats the chat action as above until the render ends, then draws the screen as usual (§8 rule 2). No extra message is left behind.

### 9.7 Albums (`plantnurse.bot.ui.albums`)

```python
class AlbumCollector:
    async def collect(self, message: Message) -> PhotoBatch | None: ...
```

A message without `media_group_id` returns a batch of one at once. Parts sharing `(chat_id, media_group_id)` are held until `ALBUM_WAIT_S` (1.5 s, injected clock) after the last part arrived; then the call made for the first-arrived part returns the batch (all parts, ascending `message_id`, at most 10, a repeated update counted once) and every other call returns `None` at once. A photo sent as an image document counts as a photo part. Flow handlers that accept photos call it themselves; the photo fallbacks get batches from the framework (§7.8). Each part still passes through the pipeline on its own (album parts are throttle-exempt), so a handler sees every part.

### 9.8 Storage helpers (`plantnurse.bot.storage`, `plantnurse.bot.container`)

```python
async def clear_chat(container: Container, chat_id: int, member_id: MemberId) -> None: ...
def get_deps(container: Container) -> BotDeps: ...                    # plantnurse.bot.container
async def screen_context(deps: BotDeps, actor: Actor, chat_id: int) -> ScreenContext: ...   # plantnurse.bot.container
```

`clear_chat` deletes every `fsm_state` row of that chat except destiny `out` (so the member's messages can still be stubbed) and the package-state key `active_plant:<member_id>`. Idempotent. T22 calls it on `member_removed`, with `chat_id` = the payload's `telegram_user_id`.

### 9.9 Links (`plantnurse.bot.ui.links`)

```python
def app_url(settings: Settings) -> str | None: ...
def plant_app_url(settings: Settings, plant_id: PlantId) -> str | None: ...
def room_app_url(settings: Settings, room_id: RoomId) -> str | None: ...
def start_link(settings: Settings, payload: str) -> str: ...
```

The URL helpers return `None` when `MINIAPP_URL` is not an https URL (§6.4). `start_link` returns `https://t.me/<TELEGRAM_BOT_USERNAME>?start=<payload>` and raises `ValidationFailed(field="payload", reason=...)` unless the payload matches `^[A-Za-z0-9_-]{1,64}$`.

## 10. Core screens (T13)

Data only through protocols; no business rule in a handler or a screen.

1. **`home`.** Plant counts by status (archived excluded); the number of items due today; the `home_checklist` lines; one button per visible `home_menu` entry; "Open app" (`web_app`, `app_url`) last when set.
2. **`plants`.** `PER_PAGE` rows per page; scopes `all`, `attention` (`Engine.attention()` order) and `room` (`room_id`; without it, a room pick). Each row: status mark, escaped name, next expected action from `Engine.upcoming` with "estimate" when `is_estimate`; each row opens `plant_card`.
3. **`plant_card`.** First open by a member who can answer fact questions (the admin, or the member who just added the plant) of a plant that is not archived (QA round 3 fixes, 2026-12-15): if package-state key `card_opened:<plant_id>` is absent, the screen writes it; if `intake_question` is registered and `Inventory.next_missing_fact(plant_id)` returns a fact, it opens `intake_question` with that fact instead (the card is on the back stack, so answering or skipping returns to it). Otherwise, in order: image (`card_image`, "Protocol: BotExtensions" rule 9); escaped name; species with confidence, or "Species not identified" (as `render.md`); room and spot; status; light verdict from `Light.light_verdict(plant_id, light_class, sun_tolerance)` with the class and tolerance of `SpeciesKnowledge.get(species_key)` (no species profile: "Light: needs the species", as `render.md`; `NotAvailable`: "Light: not available yet"); next action from `Engine.guarded_advice` with its evidence lines (`Evidence.summary`; facts attributed, estimates labelled "estimate"); the current decision's question, status suggestion and extra tasks from `DecisionStore.current(plant_id, today)`, labelled as suggestions; the `card_lines`; the visible `card_actions` buttons in order; "Open in app" (`plant_app_url`) when set.
4. **`rooms`.** The room list, each opening `room`; "Add room" for the admin when `room_setup` is registered.
5. **`room`.** Its plants (each opening `plant_card`) and windows; the visible `room_actions`; "Open in app" (`room_app_url`) when set.
6. **`today`.** What is due now (`Tasks.due_on(today)`: open and snoozed occurrences whose window includes today, plus overdue ones, without those for which `Occurrence.on_today_list(today)` is false (owner decision 2026-12-15, combined care days)), grouped by room, each item with the `today_annotations` lines and a button to `task_sheet` (or `plant_card`); then Upcoming from `Engine.upcoming(today)`: the next care day with its plant count and each plant's next expected action (estimates labelled); then the visible `today_actions`. Upcoming names the first care day after today (never today itself) and leaves out every plant whose item is already in the due list above. The due list is paged (`TodayParams.page`): a page ends at 30 item buttons or at the text budget, with Previous and Next; room patterns and Upcoming are on page 1 only (QA round 5, 2026-12-16). The next care day is the first care day after today with at least one plant that is not in today's due list; its plant count counts only those plants (QA round 5, 2026-12-16).

## 11. What is stored where

| State | Home | Notes |
|---|---|---|
| Flow state and data | `fsm_state`, destiny `default` | aiogram `FSMContext`; strategy user-in-chat; `SqliteStorage` installed with `container.set_fsm_storage` |
| Screen record and back stack | `fsm_state`, destiny `nav`, data `{"message_id", "photo", "sent_at", "screen": {"name", "params"}, "stack": [...]}` | survives restart |
| TelegramOut record | `fsm_state`, destiny `out`, data `{"latest_message_id", "keyboards": [{"message_id", "sent_at", "photo"}]}` | not removed by `clear_chat` |
| Admin onboarding progress | `fsm_state`, destiny `onboarding`, through `SqliteStorage` | not cleared by plain `/start`; removed by `clear_chat` |
| Each member's active plant | `package_state` (`bot`, `active_plant:<member_id>`) = `{"plant_id": int}` | T44 reads and writes it; `clear_chat` deletes it |
| Plant card first opened | `package_state` (`bot`, `card_opened:<plant_id>`) = `{"opened_at": <UTC ISO>}` | core plant card |
| Cadence question answered | `package_state` (`bot`, `cadence_answered:<plant_id>:<kind>`) | nudges; claimed before the engine call, given back when the engine refuses |
| Cadence questions per page | `package_state` (`bot`, `cadence_pages:<nudge_id>:<member_id>`) | nudges; a retry sends only what is missing |
| Stranger refusal day, a stranger's observed message IDs | process memory only | nothing stored about strangers (§7.3, §7.6) |
| Open action sheet per (`chat_id`, `message_id`) | process memory only | T40; lost on restart |
| Group notice sent | process memory only | |
| Throttle times, text queues, album parts, render queue | process memory only | flushed by `BotDrain` |

1. `fsm_state` rows use the aiogram storage key: `bot_id` the bot's Telegram ID, `chat_id`, `user_id` (in a private chat equal to `chat_id`), `thread_id` 0, `business_connection_id` `''`, `destiny`. `plantnurse.bot.storage.SqliteStorage` (an aiogram `BaseStorage`) is the only code that touches the table; each write is its own short transaction.
2. **Purge.** The framework subscribes `bot.core.plant_purged`: it deletes `card_opened:<plant_id>`, every `cadence_answered:<plant_id>:*` key and every `active_plant:*` key whose value names that plant. Idempotent.

## 12. Capability flags

| Flag (env, `config.md`) | On | Off, or the call fails |
|---|---|---|
| `TG_BUTTON_STYLES` (default 1) | `main` → `style="primary"`, `done` → `"success"`, `destructive` → `"danger"`, `unavailable` → `disabled=DisabledButton()` with no callback (§8.7); `neutral` no style | no request carries `style` or `disabled`; unavailable per §8.7 |
| `TG_MESSAGE_DRAFTS` (default 1) | T44 streams with `sendMessageDraft` through `TelegramOut.call` | no `sendMessageDraft` call; the `typing` action repeats until the final answer |
| `TG_RICH_MESSAGES` (default 0) | T50 sends the rich care message and health report with `sendRichMessage` through `TelegramOut.call` | the HTML version; an API error on a rich send falls back to HTML for that send |

Colour is never the only signal: destructive labels name the action ("Delete photo"); unavailable labels carry `LOCK_MARK` in both states. Confirm the exact field names and values in the Bot API 10.5 / aiogram 3.34 docs.

## 13. Messages about one plant, and the nudge sink

1. **MessageMap.** Only messages about exactly one plant for their whole life are recorded with `MessageMap.record(chat_id, message_id, plant_id)`: diagnosis cards and second opinions (T26, sent as their own message), every part of a single-plant chat answer (T44), single-plant urgent alerts (T40). Never: the navigation screen, care messages, evening reminders, quiet-week notes, claim questions, admin notices, pick lists, general answers, kind or error messages.
2. **NudgeSink.** Implemented by `plantnurse.bot.nudges` (T40) and provided with `ext.container.provide(NudgeSink, sink)`. Signature, outcomes, eligibility and retry rules: `nudges.md`. The sink sends only through `TelegramOut` with `retry_after=False` (and `call` with `retry_after=False, timed=True`; timeout or 429 → uncertain), never retries, and makes no AI call; nothing it renders calls an AI protocol. It maps `SendResult.error` `forbidden` to `DeliveryFailed` with `DeliveryReason.blocked` and `chat_not_found` to `DeliveryFailed` with `DeliveryReason.chat_not_found` (`nudges.md` NudgeSink rule 3).

## 14. Constants

Cross-package values come from `plantnurse.config.DEFAULTS` (`config.md`): `callback_throttle` (1 s), `render_coalesce` (1 s), `delivery_timeout` (10 s), `nav_screen_delete_under` (47 h), `undo_window` (10 min). Bot-only values live in `plantnurse.bot.ui.constants`:

| Name | Value | Note |
|---|---|---|
| `ALBUM_WAIT_S` | 1.5 | starting value |
| `ALBUM_MAX_PARTS` | 10 | Telegram's limit |
| `WORKING_ACTION_INTERVAL_S` | 4 | starting value (a chat action shows for about 5 s) |
| `BACK_STACK_MAX` | 10 | |
| `PER_PAGE` | 8 | |
| `KEYBOARD_RECORD_DAYS` | 30 | |
| `KEYBOARD_RECORD_MAX` | 500 | |
| `RETRY_AFTER_MAX_ATTEMPTS` | 5 | starting value |
| `CARE_LINE_MAX_UNITS` | 200 | starting value |

Texts (starting wording; T50 may reword, tests import the constants):

| Name | Text |
|---|---|
| `GROUP_NOTICE` | I only work in private chats. Please message me directly. |
| `STRANGER_REFUSAL` | Sorry, I look after one household's plants. Ask the household admin for an invite link. |
| `ERROR_LINE` | Something went wrong. Nothing was recorded twice; please try again. |
| `PERMISSION_LINE` | Only the household admin can do that. |
| `GONE_LINE` | That item no longer exists. |
| `STALE_BUTTON_LINE` | That button is out of date. |
| `UNAVAILABLE_LINE` | That is not available yet. |
| `FLOW_HINT_LINE` | Use the buttons, or tap Cancel. |
| `PHOTO_POINTER_LINE` | To add a plant from this photo, tap Add plant. |
| `SCREEN_STUB` | Menu moved below. |
| `WORKING_LINE` | Working on it… |

## Protocol: BotDrain

Test hook: flushes the bot's own buffers so tests and the end-to-end harness never wait in real time.

```python
class BotDrain(Protocol):
    async def drain(self) -> None: ...
```

Rules:

1. When `drain()` returns: every update that entered the bot's middleware chain before or during the call has finished; every per-member text queue is empty; every album the collector holds has been closed as if `ALBUM_WAIT_S` had passed and dispatched; every queued edit's coalescing window counts as elapsed and every queued Telegram operation has been performed, except operations of a chat paused by retry-after whose resume instant is after `clock.now()`, which stay queued.
2. Work triggered while draining (a handler queuing renders, a closed album reaching a handler) is drained too, repeating until nothing more is due now.
3. `drain()` never advances the clock, never fetches updates (the caller makes sure queued updates have been fetched), never runs the outbox (the foundation's) and never triggers a working-state repeat.
4. With nothing pending it returns at once and makes no Telegram call; calling it twice in a row has the effect of once.
5. A handler blocked on something outside the bot's buffers (a test fake held open) keeps `drain()` waiting; the test releases it first.
6. Production code never calls it.
7. Provided by T13 with `container.provide(BotDrain, impl)` in `register`; fake `FakeBotDrain` (T04, records calls). Consumers: T13's tests, the T42 harness (`advance_to` drains the outbox and this, repeating until both are idle), T52, T53.

## 15. Conformance suites (`tests/contracts/bot_framework.py`)

Subjects: `BotExtensionsConformance` gets `impl` = `registry.extensions("plants")` of a fresh registry and `arrange` = that `BotRegistry`; `BotRegistryConformance` gets `impl` = a fresh `BotRegistry`; `BotDrainConformance` gets `impl` = a `BotDrain`. Test screens and factories are defined in the suite.

**BotExtensionsConformance**

1. `package` is `"plants"`.
2. For every `Slot`: an added entry appears in `entries()`; `routers`, `callbacks`, `screens`, `start_payload` keep registration order; `order` slots sort by `order` with ties in registration order; fallbacks sort by `priority` with ties in registration order.
3. For every keyed slot: a second entry with the same key raises `ValidationFailed` with `field` = the slot name, and `entries()` is unchanged; the same for a duplicate screen name, screen code, start prefix, callback prefix and the same `Router` object.
4. Keys outside `^[a-z][a-z0-9_]{0,31}$` are refused.
5. Each `SingleSlot`: `get()` is `None`, then the set value; a second `set` is refused and the first value kept.
6. Actions with both or neither of `screen` and `callback`, or with intent `unavailable`, are refused.
7. Callbacks: prefix `pab` accepted; `fab` (wrong namespace), `cgo` (reserved), `p` and `pabcd` (length) refused; a factory whose worst case is exactly 64 bytes accepted and one of 65 refused; a `str` field without `max_length` refused; an `int` field named `index` refused, named `plant_id`, `page` or `rev` accepted; a `float` field refused.
8. Screens: code `pz` accepted; `fz` refused; a name outside the grammar refused; a params model with a `float` field, or whose worst-case `cgo` data exceeds 64 bytes, refused.
9. Start payloads: prefix `inv_` accepted; `Inv_`, `inv` and `abcdefghi_` refused.
10. `max_callback_bytes` and `max_screen_callback_bytes` return the worst case defined in §5 rule 2 for the suite's factories (checked against hand-computed numbers).

**BotRegistryConformance**

1. Views of two packages share entries: an entry added through one appears in the other's `entries()`; ties in `order` across packages follow package registration sequence.
2. Two views of test packages (namespace `t`) adding the same prefix `tab`: the second is refused.
3. The core view adding `cgo`, `cbk`, `cun` or `cnp` is refused.
4. `finalize()` raises naming the slot when: a `home_menu` entry names an unregistered screen; a `card_actions` screen requires a field other than `plant_id`; a `room_actions` screen does not take `room_id`; the `task_sheet` screen does not take `occurrence_id`; a `today_actions` or `settings_sections` screen has a required field.
5. A valid registry finalizes; `finalized` is true; then `add`, `set`, `extensions` and `finalize` raise `ValidationFailed(field="registry")`; `entries()` still returns everything.
6. `screen(name)` and `screen_by_code(code)` return the registered screen and `None` for unknown ones.

**BotDrainConformance**

1. `drain()` with nothing pending returns without error.
2. Two consecutive calls return without error.
3. `subject.clock.now()` is the same before and after.

## 16. Recording transport (`tests/fakes/telegram.py`, T04)

The Telegram transport every bot test and the end-to-end harness pass to `build_app` as `telegram_transport` (`app.md`). It is test code, not a protocol: no fake of its own and no suite.

```python
class RecordedMessage(BaseModel):
    model_config = ConfigDict(frozen=True)
    message_id: int
    from_bot: bool
    text: str                                              # current text, or caption of a photo, after all edits (HTML as sent)
    photo: bool
    rows: tuple[tuple[InlineKeyboardButton, ...], ...]     # current inline keyboard; () when none

class RecordingSession(BaseSession):
    def __init__(self, clock: Clock, *, bot_id: int = 1) -> None: ...
    calls: list[TelegramMethod[Any]]                       # every request in order, including failed ones
    def messages(self, chat_id: int) -> tuple[RecordedMessage, ...]: ...   # ascending message_id; deleted messages absent
    def callback_answers(self, callback_query_id: str) -> tuple[AnswerCallbackQuery, ...]: ...
    def enqueue(self, update: Update) -> None: ...
    def pending_updates(self) -> int: ...                  # enqueued updates getUpdates has not served yet
    def text(self, user_id: int, text: str) -> Update: ...
    def reply_to(self, user_id: int, message_id: int, text: str) -> Update: ...
    def photo(self, user_id: int, *, caption: str | None = None) -> Update: ...
    def album(self, user_id: int, n: int, *, caption: str | None = None) -> tuple[Update, ...]: ...
    def document_photo(self, user_id: int, *, caption: str | None = None) -> Update: ...
    def callback(self, user_id: int, message_id: int, data: str) -> Update: ...
    def repeat(self, update: Update) -> Update: ...
    def script_error(self, method: type[TelegramMethod[Any]], error: TelegramAPIError, *, chat_id: int | None = None,
                     times: int = 1) -> None: ...
    def script_timeout(self, method: type[TelegramMethod[Any]], *, chat_id: int | None = None) -> None: ...
    def assert_private_only(self, allow_notice_chat: int | None = None) -> None: ...
```

1. **Results.** Every call is recorded in `calls` and answered like Telegram: message IDs increase per chat and are shared by incoming and sent messages; edits change `messages(chat_id)`; deletes remove the message; an upload returns a new file ID. Message dates come from the injected clock. A `sendRichMessage` is stored like a `sendMessage`, its text being the rich message as HTML (bold, italic, underline, strikethrough, code and links as tags; each list item a "• " line).
2. **Updates.** `getUpdates` is served from a queue, so the real polling loop runs. Each builder makes an update for a member's private chat (chat ID = `user_id`), enqueues it and returns it: `album(n)` gives `n` photo updates sharing one `media_group_id`; `document_photo` is a photo sent as an image document carrying EXIF GPS; `callback` taps `data` on the bot message `message_id`; `repeat(update)` enqueues the same update (same `update_id`) again. `enqueue` takes any hand-built update (for example `my_chat_member` in a group, §7.2).
3. **Scripted failures.** `script_error` makes the next `times` calls of `method` (in `chat_id`, or any chat when `None`) raise `error`: for example 409 conflict on `GetUpdates`, 429 with `retry_after`, 400 "message is not modified", "message can't be deleted", "message to edit not found", "chat not found", 403 "bot was blocked by the user". `script_timeout` makes the next call of `method` raise `TelegramNetworkError` as aiogram's session does on a request timeout; the call is in `calls` and no message changes.
4. `assert_private_only` fails naming the call when any recorded call targets a chat that is not private (a negative chat ID), except one `sendMessage` of `GROUP_NOTICE` and one `leaveChat` to `allow_notice_chat`.

## 17. Rules for bot tests

Re-dating a task after a not-ready reading is the engine's (T35). A bot test on fakes asserts that the reading is recorded and the task stays open; re-dating is covered by T35's tests and the end-to-end suites.
