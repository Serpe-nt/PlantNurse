"""Configuration: environment `Settings`, `HOUSEHOLD_DEFAULTS` and `DEFAULTS` (docs/contracts/config.md).

Imports nothing from `plantnurse.domain`: the DEFAULTS mappings are keyed by enum string values.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_https_url(value: str) -> bool:
    parts = urlsplit(value)
    return parts.scheme == "https" and bool(parts.hostname)


class SettingsError(ValueError):
    """Settings failed to load. The message names the variables and never their values."""


class Settings(BaseSettings):
    """Every environment variable as a field of the same name in lower case."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        hide_input_in_errors=True,
        frozen=True,
    )

    env: Literal["dev", "test", "production"] = "production"
    telegram_bot_token: SecretStr
    telegram_bot_username: str = Field(min_length=1)
    admin_user_id: int = Field(gt=0)
    anthropic_api_key: SecretStr
    meta_api_key: SecretStr | None = None
    plantnet_api_key: SecretStr | None = None
    data_dir: Path = Path("/data")
    default_time_zone: str = "UTC"
    web_host: str = "0.0.0.0"
    web_port: int = Field(default=8080, ge=0, le=65535)
    app_port: int = Field(default=8087, ge=1, le=65535)
    plantnurse_tag: str = "latest"
    public_base_url: str = "https://plantnurse.built2spark.com"
    miniapp_url: str | None = None
    webapp_dist_dir: Path = Path("webapp/dist")
    telegram_offline: bool = False
    log_level: str = "INFO"
    web_dev_bypass: bool = False
    tg_button_styles: bool = True
    tg_message_drafts: bool = True
    tg_rich_messages: bool = False

    def __init__(self, **values: Any) -> None:
        try:
            super().__init__(**values)
        except ValidationError as exc:
            # Pydantic's own text can echo the offending input; name the variables only.
            parts = sorted(
                {
                    f"{'.'.join(str(p) for p in e['loc']).upper()} ({e['type']})"
                    for e in exc.errors()
                }
            )
            raise SettingsError("invalid settings: " + ", ".join(parts)) from None

    @field_validator("telegram_bot_token", "anthropic_api_key")
    @classmethod
    def _not_blank(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().strip():
            raise ValueError("must not be blank")
        return value

    @field_validator("telegram_bot_username")
    @classmethod
    def _bare_username(cls, value: str) -> str:
        if "@" in value or any(ch.isspace() for ch in value):
            raise ValueError("must have no @ and no whitespace")
        return value

    @field_validator("meta_api_key", "plantnet_api_key", mode="before")
    @classmethod
    def _blank_secret_is_unset(cls, value: object) -> object:
        text = value.get_secret_value() if isinstance(value, SecretStr) else value
        return None if isinstance(text, str) and not text.strip() else value

    @field_validator("default_time_zone")
    @classmethod
    def _known_zone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("unknown IANA time zone") from None
        return value

    @field_validator("log_level")
    @classmethod
    def _level_name(cls, value: str) -> str:
        level = value.upper()
        if level not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
            raise ValueError("unknown log level")
        return level

    @field_validator("public_base_url")
    @classmethod
    def _https(cls, value: str) -> str:
        if not _is_https_url(value):
            raise ValueError("must be an https URL with a host")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _miniapp_default(self) -> Settings:
        url = self.miniapp_url or f"{self.public_base_url}/app/"
        if not url.endswith("/"):
            url += "/"
        object.__setattr__(self, "miniapp_url", url)
        return self

    @property
    def has_meta_key(self) -> bool:
        return self.meta_api_key is not None

    @property
    def has_plantnet_key(self) -> bool:
        return self.plantnet_api_key is not None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "plantnurse.sqlite3"

    @property
    def lock_path(self) -> Path:
        return self.data_dir / "plantnurse.lock"

    @property
    def photos_dir(self) -> Path:
        return self.data_dir / "photos"

    @property
    def render_dir(self) -> Path:
        return self.data_dir / "render"

    @property
    def art_dir(self) -> Path:
        return self.data_dir / "art"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def webapp_dir(self) -> Path:
        return self.data_dir / "webapp"

    def secret_values(self) -> tuple[str, ...]:
        """Literal secret values, for log redaction only."""
        secrets = (self.telegram_bot_token, self.anthropic_api_key, self.meta_api_key)
        everything = (*secrets, self.plantnet_api_key)
        return tuple(s.get_secret_value() for s in everything if s is not None)


@dataclass(frozen=True)
class HouseholdDefaults:
    """Values a new household row starts with (config.md section 2)."""

    care_round_time: time = time(8, 0)
    evening_reminder_time: time = time(19, 0)
    quiet_hours_start: time = time(22, 0)
    quiet_hours_end: time = time(7, 0)
    routine_cutoff_time: time = time(20, 0)  # nothing routine after it
    evaluation_time: time = time(6, 0)
    preferred_care_days: tuple[int, ...] = ()  # ISO weekdays; none chosen
    quiet_week_note_on: bool = True
    plantnet_on: bool = False
    art_on: bool = False
    spend_soft_threshold_usd: float | None = None  # None: no notice


HOUSEHOLD_DEFAULTS = HouseholdDefaults()


def _frozen_map[K, V](items: Mapping[K, V]) -> Mapping[K, V]:
    return MappingProxyType(dict(items))


@dataclass(frozen=True)
class Defaults:
    """Shared numbers (config.md section 3). Durations are timedelta unless the name ends in
    _days or _seconds, which are int counts."""

    reminder_gap: timedelta = timedelta(hours=3)
    escalate_after: timedelta = timedelta(days=2)
    no_recipient_notice_after: timedelta = timedelta(hours=48)
    undo_window: timedelta = timedelta(minutes=10)
    claim_ttl: timedelta = timedelta(hours=2)
    snooze_allowance_days: Mapping[str, int] = field(
        default_factory=lambda: _frozen_map(
            {"drought_tolerant": 3, "average": 1, "moisture_loving": 0}
        )
    )
    ready_reading_fresh: timedelta = timedelta(hours=24)
    veto_window: timedelta = timedelta(hours=24)
    no_water_after_watering: timedelta = timedelta(hours=12)
    calibration_cycles: int = 3
    calibration_extra_checks_per_cycle: int = 1
    calibration_checks_per_day: int = 5  # household-wide
    chore_windows_days: Mapping[str, tuple[int, int]] = field(  # starting values
        default_factory=lambda: _frozen_map(
            {
                "rotate": (-7, 7),
                "clean_leaves": (-7, 7),
                "feed": (-3, 7),
                "pest_check": (-5, 5),
                "repot_check": (-14, 14),
                "intake_question": (0, 14),
            }
        )
    )
    upgrade_clean_period: timedelta = timedelta(days=14)
    stall_after: timedelta = timedelta(days=28)
    stall_after_dark: timedelta = timedelta(days=56)
    dark_month_fraction: float = 0.4
    frost_margin_c: float = 2.0
    frost_warn_within: timedelta = timedelta(hours=36)
    frost_urgent_within: timedelta = timedelta(hours=12)
    heat_temp_c: float = 30.0
    heat_dni_wm2: int = 600
    gust_kmh: int = 60
    heating_season_mean_c: float = 12.0
    heating_season_days: int = 5
    rain_event_mm: float = 2.0
    initdata_max_age: timedelta = timedelta(hours=24)
    initdata_future_skew: timedelta = timedelta(minutes=5)
    callback_throttle: timedelta = timedelta(seconds=1)
    miniapp_requests_per_10s: int = 30
    miniapp_writes_per_10s: int = 5
    miniapp_failed_auth_per_min: int = 30
    delivery_timeout: timedelta = timedelta(seconds=10)
    delivery_retries: int = 1
    nudge_retry_delay: timedelta = timedelta(seconds=60)  # starting value
    alert_open_days: int = 3  # starting value
    soil_walk_threshold: int = 5  # starting value
    items_per_plant: int = 3  # items a plant shows in a care message or reminder before a More button (owner decision 2026-12-15)
    render_coalesce: timedelta = timedelta(seconds=1)
    outbox_attempts: int = 5
    outbox_handler_timeout: timedelta = timedelta(minutes=30)  # hang guard per handler call
    tick_seconds: int = 30
    heartbeat_max_age: timedelta = timedelta(seconds=120)
    nav_screen_delete_under: timedelta = timedelta(hours=47)
    ai_max_tokens: int = 16_000
    ai_max_tokens_long: int = 32_000  # species_profile, rescue_plan
    ai_session_idle: timedelta = timedelta(minutes=30)
    ai_summary_tokens: int = 250
    ai_dossier_tokens: int = 900
    ai_decision_concurrency: int = 4
    reevaluation_collapse: timedelta = timedelta(minutes=30)
    art_image_cap: int = 500
    backup_retention_days: int = 14
    invite_ttl: timedelta = timedelta(hours=48)
    adder_edit_window: timedelta = timedelta(hours=24)
    photo_delete_window: timedelta = timedelta(hours=24)
    unlinked_photo_ttl: timedelta = timedelta(hours=48)
    quiet_week_days: int = 7
    light_class_thresholds: Mapping[str, tuple[float, float]] = field(  # starting values
        default_factory=lambda: _frozen_map(
            {
                "low_light": (0.5, 1.5),
                "medium": (1.0, 3.0),
                "bright_indirect": (2.0, 5.0),
                "some_direct_sun": (4.0, 8.0),
                "full_sun": (8.0, 15.0),
            }
        )
    )
    very_bright_factor: float = 3.0


DEFAULTS = Defaults()

# Outbox retry delays after attempt 1..4 (events.md section 1 rule 2); the fifth failure is final.
OUTBOX_BACKOFF: tuple[timedelta, ...] = (
    timedelta(seconds=1),
    timedelta(seconds=5),
    timedelta(seconds=30),
    timedelta(minutes=2),
)
