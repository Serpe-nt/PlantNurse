# Configuration

Code: `plantnurse.config` (T01, Chief-only afterwards): the `Settings` class (pydantic-settings), `HOUSEHOLD_DEFAULTS` and `DEFAULTS`. T01 builds it before the domain modules exist, so it imports nothing from `plantnurse.domain`. `.env.example` lists every environment variable below with a dummy value and a one-line comment, and sets `ENV=production`.

## 1. Environment variables

Each variable is a `Settings` field with the same name in lower case (`TELEGRAM_BOT_USERNAME` → `telegram_bot_username`, `MINIAPP_URL` → `miniapp_url`, `TG_BUTTON_STYLES` → `tg_button_styles`). Secrets are `SecretStr` and never appear in `repr`, `str` or logs. A missing or malformed required value fails at startup with a message naming the variable and nothing of its value.

| Variable | Type, default | Notes |
|---|---|---|
| `ENV` | `dev`, `test` or `production`; default `production` | |
| `TELEGRAM_BOT_TOKEN` | secret, required | Not empty or blank |
| `TELEGRAM_BOT_USERNAME` | str, required | Without `@`, no whitespace (either fails at startup); builds invite links `https://t.me/<username>?start=inv_<code>` |
| `ADMIN_USER_ID` | positive int, required | The admin's Telegram user ID, read on every start |
| `ANTHROPIC_API_KEY` | secret, required | Not empty or blank |
| `META_API_KEY` | secret, optional | Enables art generation |
| `PLANTNET_API_KEY` | secret, optional | Pl@ntNet also needs the household switch |
| `DATA_DIR` | path, default `/data` | |
| `DEFAULT_TIME_ZONE` | IANA zone, default `UTC` | Used until a city is set |
| `WEB_HOST` | default `0.0.0.0` | Inside the container |
| `WEB_PORT` | int, default `8080` | |
| `APP_PORT` | int, default `8087` | Used by compose only |
| `PLANTNURSE_TAG` | str, default `latest` | Image tag; used by compose only |
| `PUBLIC_BASE_URL` | https URL, default `https://plantnurse.built2spark.com` | |
| `MINIAPP_URL` | https URL, default `<PUBLIC_BASE_URL>/app/` | Always ends with `/`; `web_app` buttons are shown only when it is https |
| `WEBAPP_DIST_DIR` | path, default `webapp/dist` (relative to the working directory) | Built Mini App assets (`index.html`, `assets/`); absent means "Mini App not built" |
| `TELEGRAM_OFFLINE` | bool, default `0` | Web and scheduler without polling |
| `LOG_LEVEL` | default `INFO` | `sqlalchemy.engine` stays at WARNING |
| `WEB_DEV_BYPASS` | bool, default `0` | Mini App auth bypass; effective only with `ENV=dev` (`web-api.md`). With it on in any other ENV, `plantnurse.web.register` raises `RuntimeError("WEB_DEV_BYPASS requires ENV=dev")`, so `build_app` fails. The foundation does not check it |
| `TG_BUTTON_STYLES` | bool, default `1` | Capability flag: inline button `style` and `disabled` |
| `TG_MESSAGE_DRAFTS` | bool, default `1` | Capability flag: `sendMessageDraft` streaming |
| `TG_RICH_MESSAGES` | bool, default `0` | Capability flag: `sendRichMessage` |

Each capability flag has a plain fallback (`bot-framework.md`). `Settings` has two `bool` properties that say whether an optional key is set without exposing its value: `has_meta_key` (`META_API_KEY`) and `has_plantnet_key` (`PLANTNET_API_KEY`). Derived paths on `Settings`: `db_path` (`DATA_DIR/plantnurse.sqlite3`), `lock_path`, `photos_dir`, `render_dir`, `art_dir`, `backups_dir`, `webapp_dir` (`DATA_DIR/webapp`). Test settings: `ENV=test`, dummy secrets, `ADMIN_USER_ID=100001`, a temporary `DATA_DIR`.

## 2. Household settings (database, admin-editable)

Stored on the `household` row (`services.md`, `Household`). `HOUSEHOLD_DEFAULTS` in `plantnurse.config` holds the values a new household starts with:

| Setting | Default |
|---|---|
| `care_round_time` | 08:00 |
| `evening_reminder_time` | 19:00 |
| `quiet_hours_start`, `quiet_hours_end` | 22:00, 07:00 |
| `routine_cutoff_time` | 20:00 (nothing routine after it) |
| `evaluation_time` | 06:00 |
| `preferred_care_days` | none |
| `quiet_week_note_on` | true |
| `plantnet_on` | false |
| `art_on` | false |
| `spend_soft_threshold_usd` | none (no notice) |

## 3. `DEFAULTS`

A frozen dataclass instance in `plantnurse.config`; every package reads shared numbers from it, and the fakes use the same values. Durations are `timedelta`, except fields whose name ends in `_days` or `_seconds`: those are `int` counts of days or seconds. The three mappings are keyed by the string value of a `domain.md` §2 enum: `snooze_allowance_days: Mapping[str, int]` (`WateringSensitivity` values), `chore_windows_days: Mapping[str, tuple[int, int]]` (`TaskKind` values) and `light_class_thresholds: Mapping[str, tuple[float, float]]` (`LightClass` values; survival, then good growth, in mol/m²/day). The enums are `StrEnum`, so a member looks up the same entry as its value.

| Field | Value | Meaning |
|---|---|---|
| `reminder_gap` | 3 h | No evening reminder within this of a late care message |
| `escalate_after` | 2 days | Past the original latest day, a stressed or critical plant's item becomes an urgent alert |
| `no_recipient_notice_after` | 48 h | Must-do item with no eligible recipient → admin notice |
| `undo_window` | 10 min | Care entries, readings, growth, bulk batches |
| `claim_ttl` | 2 h | |
| `snooze_allowance_days` | drought_tolerant 3, average 1, moisture_loving 0 | Past the latest day |
| `ready_reading_fresh` | 24 h | |
| `veto_window` | 24 h | |
| `no_water_after_watering` | 12 h | |
| `calibration_cycles` | 3 | |
| `calibration_extra_checks_per_cycle` | 1 | |
| `calibration_checks_per_day` | 5 | Household-wide |
| `chore_windows_days` | rotate (−7, +7); clean_leaves (−7, +7); feed (−3, +7); pest_check (−5, +5); repot_check (−14, +14); intake_question (0, +14) | Starting values |
| `upgrade_clean_period` | 14 days | |
| `stall_after` | 28 days | |
| `stall_after_dark` | 56 days | |
| `dark_month_fraction` | 0.4 | Typical outdoor daily light under 40% of the yearly maximum |
| `frost_margin_c` | 2.0 | Forecast minimum at or below species minimum + this |
| `frost_warn_within` | 36 h | |
| `frost_urgent_within` | 12 h | |
| `heat_temp_c` | 30.0 | With strong direct sun |
| `heat_dni_wm2` | 600 | "Strong direct sun", beam reaching the plant |
| `gust_kmh` | 60 | |
| `heating_season_mean_c` | 12.0 | 5-day mean outdoor temperature under this |
| `heating_season_days` | 5 | |
| `rain_event_mm` | 2.0 | In 24 h on an exposed pot |
| `initdata_max_age` | 24 h | |
| `initdata_future_skew` | 5 min | |
| `callback_throttle` | 1 s | One callback per second per member; extra taps answered and ignored |
| `miniapp_requests_per_10s` | 30 | Per member |
| `miniapp_writes_per_10s` | 5 | Per member |
| `miniapp_failed_auth_per_min` | 30 | Overall |
| `delivery_timeout` | 10 s | Unacknowledged send → uncertain |
| `delivery_retries` | 1 | |
| `nudge_retry_delay` | 60 s | An uncertain delivery is retried no sooner than this after its attempt. Starting value |
| `alert_open_days` | 3 | An unacknowledged urgent alert counts as open on its own date and the next 2. Starting value |
| `soil_walk_threshold` | 5 | More first checks than this in one care message collapse into soil-walk links. Starting value |
| `render_coalesce` | 1 s | Per-chat render queue |
| `outbox_attempts` | 5 | Per subscriber |
| `outbox_handler_timeout` | 30 min | Hang guard per handler call; a timeout is a failed attempt (`events.md` §1 rule 2) |
| `tick_seconds` | 30 | |
| `heartbeat_max_age` | 120 s | |
| `nav_screen_delete_under` | 47 h | Older screens are edited to a stub |
| `ai_max_tokens` | 16,000 | Every route except the two below |
| `ai_max_tokens_long` | 32,000 | `species_profile`, `rescue_plan` |
| `ai_session_idle` | 30 min | |
| `ai_summary_tokens` | 250 | About |
| `ai_dossier_tokens` | 900 | At most about |
| `ai_decision_concurrency` | 4 | |
| `reevaluation_collapse` | 30 min | |
| `art_image_cap` | 500 | |
| `backup_retention_days` | 14 | |
| `invite_ttl` | 48 h | |
| `adder_edit_window` | 24 h | The member who added a plant may edit its facts |
| `photo_delete_window` | 24 h | The uploader may delete a photo |
| `unlinked_photo_ttl` | 48 h | An intake photo not linked to a plant is deleted after this (job `services.photo_cleanup`) |
| `quiet_week_days` | 7 | Silent days before a quiet-week note (the note comes on the eighth) |
| `light_class_thresholds` | low_light 0.5/1.5; medium 1/3; bright_indirect 2/5; some_direct_sun 4/8; full_sun 8/15 (survival / good growth, mol/m²/day, level plane) | Starting values |
| `very_bright_factor` | 3.0 | × good growth |

Package-specific constants (light physics and glazing, scorch thresholds, pest protocol series, estimator base intervals and factors, outdoor geometry, chore intervals, AI fence caps and timeouts, bot paging) live in the owning package's constants module with a one-line note each; starting values are marked.

## 4. Dependencies (pinned in the foundation)

Runtime: aiogram 3.34.x, anthropic (latest stable), SQLAlchemy 2.x, aiosqlite, Alembic, pydantic 2, pydantic-settings, FastAPI, uvicorn, httpx, pvlib 0.16.x, NumPy, pandas, matplotlib, Pillow, rapidfuzz, tzdata. Dev: pytest, pytest-asyncio, time-machine, hypothesis, pytest-socket, respx, syrupy, ruff, mypy and the stubs it needs. Web (`webapp/package.json`, T23): Vite, TypeScript, Preact, vitest. A track that needs another dependency files a request.
