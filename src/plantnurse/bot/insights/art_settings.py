"""Settings, Art (admin): switch art, approve or reject pending pictures, generate with a confirmation."""

from __future__ import annotations

import logging
from contextlib import suppress
from enum import StrEnum

from aiogram import Router
from aiogram.types import CallbackQuery

from plantnurse.bot.insights.callbacks import ArtAct, ArtCb
from plantnurse.bot.insights.constants import ASSET_WORDS, NOT_ALLOWED_LINE, PORTRAIT_LINE
from plantnurse.bot.insights.images import art_ref  # noqa: F401
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import BackCallback, screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.art import ART_IMAGE_COST_USD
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
from plantnurse.domain.errors import PlantNurseError, Refused
from plantnurse.domain.ids import ArtAssetId
from plantnurse.domain.services import SettingsUpdate

logger = logging.getLogger(__name__)

REFUSAL_TEXT = {
    "no_key": "There is no Meta key, so nothing can be generated.",
    "art_off": "Art is off. Turn it on first.",
    "already_running": "A generation run is already under way. Try again in a few minutes.",
    "cap_reached": "The picture limit is reached. No more can be generated.",
    "already_pending": "That picture is already waiting for a decision.",
    "not_in_catalogue": "That picture is no longer part of the set.",
    "not_pending": "That picture was already decided.",
}


def asset_label(key: str) -> str:
    """An art key in plain words: "avatar:2" reads "bot profile picture 2"."""
    kind, _, rest = key.partition(":")
    pattern = ASSET_WORDS.get(kind)
    return (
        pattern.format(rest.replace("_", " "))
        if pattern
        else key.replace(":", " ").replace("_", " ")
    )


class Confirm(StrEnum):
    none = "none"
    generate = "generate"
    regenerate = "regenerate"


class ArtParams(ScreenParams):
    page: int = 0  # which pending picture is shown
    confirm: Confirm = Confirm.none
    asset_id: int = 0  # the picture a confirmation is about


def refusal_text(exc: Refused) -> str:
    return REFUSAL_TEXT.get(exc.code, "That did not work. Nothing was changed.")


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
        lines = ["🖼 <b>Art</b>", f"Art is {'on' if usage.art_on else 'off'}."]
        if not usage.key_configured:
            lines.append("There is no Meta key, so pictures cannot be generated.")
            return View(text="\n".join(lines))
        counts = f"Pictures generated: {usage.generated} of {usage.cap} allowed · {usage.pending} waiting for a decision"
        if params.confirm is not Confirm.none:
            return self._confirm(params, counts, usage.missing)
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
                f"<b>Waiting: {esc(asset_label(str(asset.key)))}</b> (try {asset.version}) · {index + 1} of {len(pending)}",
                esc(item.note),
            ]
            if item.served_asset_id is not None:
                lines.append("Approving it replaces the picture in use now.")
            photo = PhotoRef(data=item.path.read_bytes(), filename=item.path.name)
            aid = int(asset.asset_id)
            rows.append(
                (
                    Button(
                        label="✅ Approve",
                        intent=ButtonIntent.done,
                        callback_data=ArtCb(act=ArtAct.approve, asset_id=aid).pack(),
                    ),
                    Button(
                        label="✖ Reject",
                        intent=ButtonIntent.destructive,
                        callback_data=ArtCb(act=ArtAct.reject, asset_id=aid).pack(),
                    ),
                )
            )
            second = [
                screen_button(
                    reg,
                    "🔁 Regenerate this one",
                    "art_settings",
                    ArtParams(page=index, confirm=Confirm.regenerate, asset_id=aid),
                )
            ]
            if len(pending) > 1:
                second.append(
                    screen_button(
                        reg, "Next ▶", "art_settings", ArtParams(page=(index + 1) % len(pending))
                    )
                )
            rows.append(tuple(second))
        else:
            lines.append("Nothing is waiting for a decision.")
        if usage.missing:
            rows.append(
                (
                    screen_button(
                        reg,
                        f"✨ Generate missing ({usage.missing})",
                        "art_settings",
                        ArtParams(confirm=Confirm.generate),
                        intent=ButtonIntent.main if not pending else ButtonIntent.neutral,
                    ),
                )
            )
        rows.append(
            (
                Button(
                    label="Turn art off" if usage.art_on else "Turn art on",
                    callback_data=ArtCb(act=ArtAct.off if usage.art_on else ArtAct.on).pack(),
                ),
            )
        )
        rows.append(
            (
                Button(
                    label="Plant portrait",
                    intent=ButtonIntent.unavailable,
                    key="portrait",
                    reason=PORTRAIT_LINE,
                ),
            )
        )
        lines += ["", esc(PORTRAIT_LINE)]
        disclosure = await deps.art.disclosure()
        if disclosure:
            lines.append(esc(disclosure))
        return View(text="\n".join(lines), photo=photo, rows=tuple(rows))

    @staticmethod
    def _confirm(params: ArtParams, counts: str, missing: int) -> View:
        what = (
            f"This asks Meta to draw up to {missing} new pictures."
            if params.confirm is Confirm.generate
            else "This rejects the picture shown and asks Meta to draw a new one."
        )
        text = (
            "⚠️ <b>This spends Meta credit</b>\n"
            f"{esc(what)} Each picture costs about ${ART_IMAGE_COST_USD}.\n{esc(counts)}"
        )
        go = ArtAct.generate_ok if params.confirm is Confirm.generate else ArtAct.regenerate_ok
        yes = Button(
            label="Yes, spend the credit",
            intent=ButtonIntent.destructive,
            callback_data=ArtCb(act=go, asset_id=params.asset_id).pack(),
        )
        return View(
            text=text, rows=((yes,), (Button(label="Cancel", callback_data=BackCallback().pack()),))
        )


def build_router() -> Router:
    router = Router(name="insights_art")

    @router.callback_query(ArtCb.filter())
    async def on_art(
        query: CallbackQuery, callback_data: ArtCb, actor: Actor, deps: BotDeps, nav: Navigator
    ) -> None:
        if not actor.is_admin:  # a button this member never saw
            await nav.refresh(notice=NOT_ALLOWED_LINE)
            return
        act = callback_data.act
        asset_id = ArtAssetId(callback_data.asset_id)
        notice: str | None = None
        try:
            if act is ArtAct.approve:
                await deps.art.approve(actor, asset_id)
                notice = "Approved. It is used from now on."
            elif act is ArtAct.reject:
                await deps.art.reject(actor, asset_id)
                notice = "Rejected."
            elif act in (ArtAct.on, ArtAct.off):
                await deps.household.update_settings(actor, SettingsUpdate(art_on=act is ArtAct.on))
            elif act is ArtAct.generate_ok:
                async with nav.working():
                    report = await deps.art.generate_missing(actor)
                notice = f"Generated {len(report.generated)} pictures. They wait for your decision."
                await nav.back(notice=notice)
                return
            elif act is ArtAct.regenerate_ok:
                async with nav.working():
                    with suppress(Refused):  # already decided: a new version is still wanted
                        await deps.art.reject(actor, asset_id)
                    await deps.art.regenerate(actor, asset_id)
                await nav.back(notice="A new picture was generated. It waits for your decision.")
                return
        except Refused as exc:
            notice = refusal_text(exc)
        except PlantNurseError as exc:
            logger.info("art action failed", extra={"error_type": type(exc).__name__})
            notice = "That did not work. Nothing was changed."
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
