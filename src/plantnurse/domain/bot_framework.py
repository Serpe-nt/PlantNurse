"""Bot framework: screens, views, registry protocols, slot entries and callback sizes.

Mirrors docs/contracts/bot-framework.md sections 2 to 5. Types only; the framework itself
(plantnurse.bot) is built by T13. TelegramOut, Navigator and the other helpers of section 9, the
constants of section 14 and the recording transport (section 16) are not declared here.
"""

from __future__ import annotations

import re
import types
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import (
    Annotated,
    Any,
    ClassVar,
    Final,
    Generic,
    Protocol,
    TypeVar,
    Union,
    get_args,
    get_origin,
)

from aiogram import Router
from aiogram.filters.callback_data import CallbackData
from aiogram.types import Message
from pydantic import AwareDatetime, BaseModel, ConfigDict, SerializeAsAny, model_validator

from plantnurse.clock import Clock
from plantnurse.config import Settings
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.ai import (
    Chat,
    LedgerQueries,
    PhotoComparison,
    PlantIntelligence,
    SpeciesKnowledge,
    Translations,
)
from plantnurse.domain.ai import Router as PlantRouter
from plantnurse.domain.art import ArtLibrary
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import DecisionStore, Engine
from plantnurse.domain.enums import Language, LazyFact
from plantnurse.domain.errors import ValidationFailed
from plantnurse.domain.ids import AttachmentId, OccurrenceId, PlantId, RoomId
from plantnurse.domain.light_weather import Light, Weather
from plantnurse.domain.nudges import NudgeStore
from plantnurse.domain.render import Render
from plantnurse.domain.services import (
    Care,
    Health,
    Household,
    Inventory,
    MessageMap,
    Notes,
    Occurrence,
    Photos,
    Plant,
    Room,
    Tasks,
    Users,
)
from plantnurse.events import EventBus
from plantnurse.state import StateHandle

T = TypeVar("T")
P = TypeVar("P", bound="ScreenParams")
E = TypeVar("E")

CALLBACK_DATA_MAX_BYTES: Final = 64  # Telegram's limit (section 5 rule 2)
_INT_WIDTH: Final = 16  # 2^53 - 1 has 16 digits (section 5 rule 2)
_KEY_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,15}$")


# --- section 3: screens and views -------------------------------------------------------------------


class ScreenParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Screen(ABC, Generic[P]):  # noqa: UP046 - the contract writes the TypeVar form
    """Implementations subclass this. Not a protocol: no fake, no suite."""

    name: ClassVar[str]  # unique, ^[a-z][a-z0-9_]{0,23}$
    code: ClassVar[
        str
    ]  # unique, ^[cfpnhit][a-z0-9]{1,3}$, first letter = the package's namespace letter
    params_model: ClassVar[type[ScreenParams]]
    admin_only: ClassVar[bool] = False

    @abstractmethod
    async def render(self, ctx: ScreenContext, params: P) -> View: ...

    async def on_open(self, ctx: ScreenContext, params: P) -> None:
        """Awaited once when the navigator opens this screen from another one (section 8 rule 13)."""
        return None


class ScreenRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    # None: the screen's params_model() with defaults
    params: SerializeAsAny[ScreenParams] | None = None


@dataclass(frozen=True)
class ScreenContext:
    actor: Actor
    chat_id: int
    deps: BotDeps
    now: AwareDatetime  # aware UTC, from the clock when the update or call started
    today: date  # household-local date of now
    lang: Language = Language.en  # the language of the member the screen is drawn for (i18n.md)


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
    weather: Weather  # includes geocoding
    intelligence: PlantIntelligence
    species: SpeciesKnowledge
    photo_comparison: PhotoComparison
    chat: Chat
    plant_router: (
        PlantRouter  # the ai Router protocol, imported as PlantRouter to avoid aiogram's Router
    )
    ledger: LedgerQueries
    translations: Translations  # i18n.md section 5
    render: Render
    art: ArtLibrary
    events: EventBus  # container.events (app.md)
    state: StateHandle  # container.state_for("bot") (app.md)
    clock: Clock
    settings: Settings


class ButtonIntent(StrEnum):
    main = "main"
    done = "done"
    destructive = "destructive"
    unavailable = "unavailable"
    neutral = "neutral"


class Button(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str  # plain text, not HTML; non-empty
    intent: ButtonIntent = ButtonIntent.neutral
    callback_data: str | None = None  # at most 64 bytes UTF-8
    url: str | None = None
    web_app: str | None = None  # absolute https URL (section 6.4)
    copy_text: str | None = None  # Bot API CopyTextButton text, 1-256 characters
    key: str | None = None  # unavailable buttons only: ^[a-z][a-z0-9_]{0,15}$
    reason: str | None = None  # unavailable buttons only: one-line plain-text reason

    @model_validator(mode="after")
    def _check(self) -> Button:
        """Section 3 rule 2: action fields; section 5 rule 2: callback size."""
        actions = [self.callback_data, self.url, self.web_app, self.copy_text]
        n_actions = sum(a is not None for a in actions)
        if self.intent is ButtonIntent.unavailable:
            ok = n_actions == 0 and self.key is not None and self.reason is not None
        else:
            ok = n_actions == 1 and self.key is None and self.reason is None
        if not ok:
            raise ValidationFailed(field="button", reason="action_fields")
        if not self.label:
            raise ValidationFailed(field="label", reason="empty")
        if self.key is not None and not _KEY_RE.fullmatch(self.key):
            raise ValidationFailed(field="key", reason="bad_key")
        if (
            self.callback_data is not None
            and len(self.callback_data.encode("utf-8")) > CALLBACK_DATA_MAX_BYTES
        ):
            raise ValidationFailed(field="callback_data", reason="callback_too_long")
        if self.copy_text is not None and not 1 <= len(self.copy_text) <= 256:
            raise ValidationFailed(field="copy_text", reason="bad_length")
        return self


class PhotoRef(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    file_id: str | None = None  # a stored Telegram file ID
    data: bytes | None = None  # image bytes to upload
    filename: str = "image.png"
    remember: Callable[[str], Awaitable[None]] | None = (
        None  # called once with the new file ID after uploading data
    )

    @model_validator(mode="after")
    def _one_source(self) -> PhotoRef:
        """Section 3 rule 3: exactly one of file_id and data."""
        if (self.file_id is None) == (self.data is None):
            raise ValidationFailed(field="photo", reason="file_id_or_data")
        return self


class View(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str  # Telegram HTML; every user or model string inside went through esc()
    photo: PhotoRef | None = None  # set: a photo message whose caption is text
    rows: tuple[tuple[Button, ...], ...] = ()
    back: bool = True  # navigation screens only: add Back when the back stack is non-empty


class PhotoBatch(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    chat_id: int
    media_group_id: str | None  # None: a single photo
    messages: tuple[
        Message, ...
    ]  # aiogram messages, ascending message_id, 1-10 parts, each update once
    caption: str | None  # first non-empty caption among the parts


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
)  # descriptions: starting wording; T50's scripts/set_bot_profile.py sets the same constant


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
    occurrence_id: OccurrenceId | None = None  # set when opened from an intake_question occurrence


class CheckSoilParams(ScreenParams):
    plant_id: PlantId
    occurrence_id: OccurrenceId | None = None


class SoilWalkParams(ScreenParams):
    room_id: RoomId | None = None  # None: pick a room first
    page: int = 0


class TriageParams(ScreenParams):
    plant_id: PlantId | None = None  # None: the severity list
    photo_id: AttachmentId | None = None


# --- BotExtensions: slots and entries ---------------------------------------------------------------


class Slot(Protocol[E]):
    def add(self, entry: E) -> None: ...
    def entries(self) -> tuple[E, ...]: ...  # every package's entries, ordered per rule 3


class SingleSlot(Protocol[E]):
    def set(self, entry: E) -> None: ...
    def get(self) -> E | None: ...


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
    lines: Callable[[ScreenContext], Awaitable[tuple[str, ...]]]  # HTML lines, may be empty


class CardAction(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    label: str
    order: int
    intent: ButtonIntent = ButtonIntent.neutral
    visible: Callable[[ScreenContext, Plant], bool] | None = None  # None: every member
    screen: str | None = None  # opened with PlantParams(plant_id=plant.id)
    callback: Callable[[Plant], str] | None = None  # packed data of the package's own factory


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
    screen: str | None = None  # opened with RoomParams(room_id=room.id)
    callback: Callable[[Room], str] | None = None


class TodayAnnotationsEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    order: int
    annotate: Callable[
        [ScreenContext, tuple[Occurrence, ...]], Awaitable[Mapping[OccurrenceId, str]]
    ]


class TodayAction(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    label: str
    order: int
    intent: ButtonIntent = ButtonIntent.neutral
    visible: Callable[[ScreenContext], bool] | None = None
    screen: str | None = None  # opened with its default params
    callback: Callable[[], str] | None = None


class StartPayloadEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    prefix: str  # ^[a-z]{1,8}_$
    handler: Callable[..., Awaitable[None]]  # handler(message, *, start_arg: str, **data)


class TextFallbackEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    priority: int  # 0-1000, lower runs first
    handle: Callable[..., Awaitable[bool]]  # handle(message, **data) -> handled


class PhotoFallbackEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    priority: int
    handle: Callable[..., Awaitable[bool]]  # handle(batch: PhotoBatch, **data) -> handled


class CareMessageLinesEntry(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    order: int
    line: Callable[[ScreenContext], Awaitable[str | None]]  # at most one HTML line


class SettingsSection(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    key: str
    label: str
    order: int
    screen: str
    admin_only: bool = True
    visible: Callable[[ScreenContext], bool] | None = (
        None  # e.g. Art only when Settings.has_meta_key
    )


class BotExtensions(Protocol):
    @property
    def package(self) -> str: ...
    @property
    def container(self) -> Container: ...
    @property
    def routers(self) -> Slot[Router]: ...  # aiogram Router
    @property
    def callbacks(self) -> Slot[type[CallbackData]]: ...  # the callback-prefix registry (section 5)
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
    def task_sheet(self) -> SingleSlot[str]: ...  # a screen name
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


class BotRegistry(Protocol):
    def extensions(self, package: str) -> BotExtensions: ...
    def finalize(self) -> None: ...
    @property
    def finalized(self) -> bool: ...
    def screen(self, name: str) -> Screen[Any] | None: ...
    def screen_by_code(self, code: str) -> Screen[Any] | None: ...


class BotDrain(Protocol):
    async def drain(self) -> None: ...


# --- section 5: callback data size ------------------------------------------------------------------


def _strip_optional(annotation: Any) -> Any:
    """`X | None` is sized as X."""
    if get_origin(annotation) in (Union, types.UnionType):
        rest = [a for a in get_args(annotation) if a is not type(None)]
        if len(rest) == 1:
            return rest[0]
    return annotation


def _field_width(name: str, annotation: Any, metadata: Sequence[Any]) -> int:
    """Worst-case bytes of one packed value (section 5 rule 2)."""
    ann = _strip_optional(annotation)
    if get_origin(ann) is Annotated:  # Optional[Annotated[...]] keeps its limits inside the union
        ann, *inner = get_args(ann)
        # Field(...) inside Annotated is a FieldInfo whose own metadata holds the MaxLen
        metadata = [*metadata, *(x for m in inner for x in (getattr(m, "metadata", None) or [m]))]
    ann = getattr(ann, "__supertype__", ann)  # NewType IDs are ints
    if ann is bool:
        return 1
    if ann is int:
        if name == "page" or name == "rev" or name.endswith("_id"):
            return _INT_WIDTH
        raise ValidationFailed(field=name, reason="int_field_name")
    if isinstance(ann, type) and issubclass(ann, StrEnum):
        return max(len(member.value.encode("utf-8")) for member in ann)
    if ann is str:
        limits = [m.max_length for m in metadata if getattr(m, "max_length", None) is not None]
        if not limits:
            raise ValidationFailed(field=name, reason="str_without_max_length")
        return int(min(limits))
    raise ValidationFailed(field=name, reason="unsupported_type")


def _fields_width(model: type[BaseModel]) -> int:
    return sum(
        1 + _field_width(name, info.annotation, info.metadata)
        for name, info in model.model_fields.items()
    )


def max_callback_bytes(factory: type[CallbackData]) -> int:
    """Worst-case packed size of a CallbackData factory, in bytes (bot-framework.md section 5 rule 2)."""
    return len(factory.__prefix__.encode("utf-8")) + _fields_width(factory)


def max_screen_callback_bytes(code: str, params_model: type[ScreenParams]) -> int:
    """Worst-case size of the cgo data that opens a screen (section 5 rule 2 and rule 7)."""
    return len("cgo:") + len(code.encode("utf-8")) + _fields_width(params_model)
