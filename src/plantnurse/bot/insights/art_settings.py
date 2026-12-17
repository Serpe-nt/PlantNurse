"""Settings, Art (admin): switch art, approve or reject pending pictures, generate with a confirmation."""

from __future__ import annotations

import logging
from contextlib import suppress
from enum import StrEnum

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import ArtAct, ArtCb
from plantnurse.bot.insights.copy import COPY
from plantnurse.bot.insights.images import art_ref  # noqa: F401
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import BackCallback, screen_button
from plantnurse.bot.ui.copy import on_off
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.art import (
    APPROVAL_NOTE,
    APPROVAL_NOTE_TEXT,
    ART_IMAGE_COST_USD,
    UI_ASSETS,
    GenerationReport,
)
from plantnurse.domain.bot_framework import (
    BotDeps,
    BotExtensions,
    Button,
    ButtonIntent,
    PhotoRef,
    Screen,
    ScreenContext,
    ScreenParams,
    SettingsSection,
    View,
)
from plantnurse.domain.enums import ArtState, Language
from plantnurse.domain.errors import PlantNurseError, Refused
from plantnurse.domain.ids import ArtAssetId
from plantnurse.domain.services import SettingsUpdate
from plantnurse.i18n import fmt_number

logger = logging.getLogger(__name__)

REFUSAL_CODES = (
    "no_key",
    "art_off",
    "already_running",
    "cap_reached",
    "already_pending",
    "not_in_catalogue",
    "not_pending",
)
UI_KEYS = frozenset(f"{area}.{name}" for area, name in UI_ASSETS)
REFUSAL_TEXT = {c: COPY.t(Language.en, f"art.r.{c}") for c in REFUSAL_CODES}  # English


def asset_label(key: str, lang: Language = Language.en) -> str:
    """An art key in plain words: "avatar:2" reads "bot profile picture 2"."""
    kind, _, rest = key.partition(":")
    if kind in ("species", "backdrop", "avatar", "splash"):
        return COPY.t(lang, f"asset.{kind}", name=rest.replace("_", " "))
    if kind == "ui" and rest in UI_KEYS:
        return COPY.t(lang, f"asset.ui.{rest}")
    return key.replace(":", " ").replace("_", " ")


class Confirm(StrEnum):
    none = "none"
    generate = "generate"
    regenerate = "regenerate"


class ArtParams(ScreenParams):
    page: int = 0  # which pending picture is shown
    confirm: Confirm = Confirm.none
    asset_id: int = 0  # the picture a confirmation is about


def refusal_text(exc: Refused, lang: Language = Language.en) -> str:
    return COPY.t(lang, f"art.r.{exc.code}" if exc.code in REFUSAL_CODES else "art.r.default")


class ArtSettingsScreen(Screen[ArtParams]):
    name = "art_settings"
    code = "ia"
    params_model = ArtParams
    admin_only = True

    def __init__(self, container: Container) -> None:
        self._c = container

    async def render(self, ctx: ScreenContext, params: ArtParams) -> View:
        reg = registry_of(self._c)
        deps = ctx.deps
        usage = await deps.art.usage()
        lang = ctx.lang
        lines = [
            COPY.t(lang, "art.title"),
            COPY.t(lang, "art.state", state=on_off(lang, usage.art_on)),
        ]
        if not usage.key_configured:
            lines.append(COPY.t(lang, "art.no_key"))
            return View(text="\n".join(lines))
        counts = COPY.t(
            lang,
            "art.counts",
            g=usage.generated,
            cap=usage.cap,
            p=COPY.n(lang, "art.pending", usage.pending),
        )
        # an open spend prompt that generation would now refuse falls back to the plain screen
        asks = params.confirm is not Confirm.none and usage.generation_available
        if params.confirm is Confirm.generate and not usage.missing:
            asks = False
        if asks:
            return self._confirm(params, counts, usage.missing, lang)
        lines.append(counts)
        rows: list[tuple[Button, ...]] = []
        pending = await deps.art.pending()
        photo: PhotoRef | None = None
        if pending:
            index = min(max(params.page, 0), len(pending) - 1)
            item = pending[index]
            asset = item.asset
            lines += [
                "",
                COPY.t(
                    lang,
                    "art.waiting",
                    label=esc(asset_label(str(asset.key), lang)),
                    v=asset.version,
                    i=index + 1,
                    n=len(pending),
                ),
                esc(APPROVAL_NOTE_TEXT[lang] if item.note == APPROVAL_NOTE else item.note),
            ]
            if item.served_asset_id is not None:
                lines.append(COPY.t(lang, "art.replaces"))
            file_ok = True
            try:
                photo = PhotoRef(data=item.path.read_bytes(), filename=item.path.name)
            except OSError:  # the file is gone: it can only be rejected, never approved
                file_ok = False
                logger.warning("pending art file missing", extra={"asset_id": int(asset.asset_id)})
                lines.append(COPY.t(lang, "art.file_missing"))
            aid = int(asset.asset_id)
            decide = [
                Button(
                    label=COPY.t(lang, "art.reject"),
                    intent=ButtonIntent.destructive,
                    callback_data=ArtCb(act=ArtAct.reject, asset_id=aid).pack(),
                )
            ]
            if file_ok:
                decide.insert(
                    0,
                    Button(
                        label=COPY.t(lang, "art.approve"),
                        intent=ButtonIntent.done,
                        callback_data=ArtCb(act=ArtAct.approve, asset_id=aid).pack(),
                    ),
                )
            rows.append(tuple(decide))
            second = []
            if usage.generation_available:  # a regenerate that cannot draw would only reject
                second.append(
                    screen_button(
                        reg,
                        COPY.t(lang, "art.regen"),
                        "art_settings",
                        ArtParams(page=index, confirm=Confirm.regenerate, asset_id=aid),
                    )
                )
            if len(pending) > 1:
                second.append(
                    screen_button(
                        reg,
                        COPY.t(lang, "art.next"),
                        "art_settings",
                        ArtParams(page=(index + 1) % len(pending)),
                    )
                )
            rows.append(tuple(second))
        else:
            lines.append(COPY.t(lang, "art.none_waiting"))
        if usage.missing and usage.generation_available:  # a spend prompt that must refuse is a lie
            rows.append(
                (
                    screen_button(
                        reg,
                        COPY.t(lang, "art.generate", n=usage.missing),
                        "art_settings",
                        ArtParams(confirm=Confirm.generate),
                        intent=ButtonIntent.main if not pending else ButtonIntent.neutral,
                    ),
                )
            )
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "art.turn_off" if usage.art_on else "art.turn_on"),
                    callback_data=ArtCb(act=ArtAct.off if usage.art_on else ArtAct.on).pack(),
                ),
            )
        )
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "art.portrait_button"),
                    intent=ButtonIntent.unavailable,
                    key="portrait",
                    reason=COPY.t(lang, "art.portrait"),
                ),
            )
        )
        lines += ["", esc(COPY.t(lang, "art.portrait"))]
        disclosure = await deps.art.disclosure(lang=lang)
        if disclosure:
            lines.append(esc(disclosure))
        return View(text="\n".join(lines), photo=photo, rows=tuple(rows))

    @staticmethod
    def _confirm(
        params: ArtParams, counts: str, missing: int, lang: Language = Language.en
    ) -> View:
        what = (
            COPY.n(lang, "art.confirm_generate", missing)
            if params.confirm is Confirm.generate
            else COPY.t(lang, "art.confirm_regen")
        )
        text = COPY.t(
            lang,
            "art.confirm_title",
            what=esc(what),
            cost=fmt_number(lang, float(ART_IMAGE_COST_USD), 2),
            counts=esc(counts),
        )
        go = ArtAct.generate_ok if params.confirm is Confirm.generate else ArtAct.regenerate_ok
        yes = Button(
            label=COPY.t(lang, "art.yes"),
            intent=ButtonIntent.destructive,
            callback_data=ArtCb(act=go, asset_id=params.asset_id).pack(),
        )
        return View(
            text=text,
            rows=(
                (yes,),
                (Button(label=COPY.t(lang, "art.cancel"), callback_data=BackCallback().pack()),),
            ),
        )


def generated_notice(report: GenerationReport, lang: Language = Language.en) -> str:
    """What a generate run did, including why it stopped early."""
    parts = [
        COPY.n(lang, "art.generated", len(report.generated))
        if report.generated
        else COPY.t(lang, "art.generated_none")
    ]
    if report.stopped_on_errors:
        parts.append(COPY.t(lang, "art.stopped_errors"))
    elif report.failed:
        parts.append(COPY.n(lang, "art.failed", len(report.failed)))
    if report.stopped_at_cap:
        parts.append(COPY.t(lang, "art.stopped_cap"))
    return " ".join(parts)


def build_router() -> Router:
    router = Router(name="insights_art")

    @router.callback_query(ArtCb.filter())
    async def on_art(
        query: CallbackQuery,
        callback_data: ArtCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        ctx: ScreenContext,
    ) -> None:
        lang = ctx.lang
        if not actor.is_admin:  # a button this member never saw
            await nav.refresh(notice=COPY.t(lang, "line.not_allowed"))
            return
        act = callback_data.act
        asset_id = ArtAssetId(callback_data.asset_id)
        notice: str | None = None
        try:
            if act is ArtAct.approve:
                shown = next(
                    (p for p in await deps.art.pending() if p.asset.asset_id == asset_id), None
                )
                if (
                    shown is not None and not shown.path.exists()
                ):  # a stale Approve: never serve nothing
                    await nav.refresh(notice=COPY.t(lang, "art.file_missing"))
                    return
                await deps.art.approve(actor, asset_id)
                notice = COPY.t(lang, "art.approved")
            elif act is ArtAct.reject:
                await deps.art.reject(actor, asset_id)
                notice = COPY.t(lang, "art.rejected")
            elif act in (ArtAct.on, ArtAct.off):
                await deps.household.update_settings(actor, SettingsUpdate(art_on=act is ArtAct.on))
            elif act is ArtAct.generate_ok:
                async with nav.working():
                    report = await deps.art.generate_missing(actor)
                await nav.back(notice=generated_notice(report, lang))
                return
            elif act is ArtAct.regenerate_ok:
                key = "art.regen_failed"
                async with nav.working():
                    try:
                        # The service checks key, switch, running and cap before anything else, so a
                        # refusal here changes nothing; "already_pending" means those gates passed.
                        asset = await deps.art.regenerate(actor, asset_id)
                    except Refused as exc:
                        if exc.code != "already_pending":
                            raise
                        with suppress(Refused):  # already decided: a new version is still wanted
                            await deps.art.reject(actor, asset_id)
                        try:  # the service has no replace step: say so if the rejection stands alone
                            asset = await deps.art.regenerate(actor, asset_id)
                        except (PlantNurseError, OSError) as failure:
                            logger.warning(
                                "art regenerate failed after reject",
                                extra={"error_type": type(failure).__name__},
                            )
                            asset = None
                            key = "art.regen_lost"
                if asset is not None and asset.state is ArtState.pending:
                    key = "art.regenerated"
                await nav.back(notice=COPY.t(lang, key))
                return
        except Refused as exc:
            notice = refusal_text(exc, lang)
        except PlantNurseError as exc:
            logger.info("art action failed", extra={"error_type": type(exc).__name__})
            notice = COPY.t(lang, "art.r.default")
        await nav.refresh(notice=notice)

    return router


def register(ext: BotExtensions) -> None:
    ext.screens.add(ArtSettingsScreen(ext.container))
    ext.callbacks.add(ArtCb)
    ext.routers.add(build_router())
    ext.settings_sections.add(
        SettingsSection(
            key="art",
            label="🖼 Art",
            order=70,
            screen="art_settings",
            visible=lambda ctx: ctx.deps.settings.has_meta_key,
        )
    )
