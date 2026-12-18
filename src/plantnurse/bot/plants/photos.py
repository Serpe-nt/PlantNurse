"""New photo and the photo list: attach to the timeline, delete within the window (brief steps 7 and 8)."""

from __future__ import annotations

from typing import Any
from zoneinfo import ZoneInfo

from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from plantnurse.bot.plants.callbacks import PhCb, PhPageCb
from plantnurse.bot.plants.common import (
    FlowStore,
    PhotoFetchFailed,
    fetch_file,
    make_router,
    markers,
    member_name,
    photo_failure_line,
    photo_op_id,
    photo_part,
    set_marker,
)
from plantnurse.bot.plants.constants import PHOTOS_ALL, PHOTOS_PER_PAGE
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.registry import registry_of
from plantnurse.bot.ui.callbacks import screen_button
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.paging import page_row, paginate
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    PagedPlantParams,
    PhotoBatch,
    PhotoRef,
    PlantParams,
    Screen,
    ScreenContext,
    TriageParams,
    View,
)
from plantnurse.domain.enums import PhotoSize, PhotoSource
from plantnurse.domain.errors import PermissionDenied, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId
from plantnurse.i18n import fmt_date


class NewPhotoScreen(Screen[PlantParams]):
    name = "new_photo"
    code = "pn"
    params_model = PlantParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def on_open(self, ctx: ScreenContext, params: PlantParams) -> None:
        """A fresh open starts clean: an earlier upload is not "just added"."""
        await self._flows.drop_marker(ctx.chat_id, "np", str(params.plant_id))

    async def render(self, ctx: ScreenContext, params: PlantParams) -> View:
        lang = ctx.lang
        plant = await ctx.deps.inventory.plant(params.plant_id)
        head = COPY.t(lang, "photo.new_head", name=esc(plant.nickname))
        data = await self._flows.data(ctx.chat_id)
        added = markers(data, "np").get(str(plant.id))
        ids: list[int] = []
        if added:  # a photo deleted since the upload is no longer "added"
            live = {
                int(a.id) for a in await ctx.deps.photos.attachments(plant.id, limit=PHOTOS_ALL)
            }
            ids = [i for i in added["ids"] if i in live]
        if not ids:
            return View(
                text=f"{head}\n{COPY.t(lang, 'photo.new_hint')}",
            )
        reg = registry_of(self._c)
        return View(
            text=f"{head}\n{COPY.n(lang, 'photo.added', len(ids))}",
            rows=(
                (
                    screen_button(
                        reg,
                        COPY.t(lang, "photo.diagnose_with"),
                        "triage",
                        TriageParams(plant_id=plant.id, photo_id=ids[0]),
                        intent=ButtonIntent.main,
                    ),
                ),
                (
                    screen_button(
                        reg,
                        COPY.t(lang, "photo.see"),
                        "photos",
                        PagedPlantParams(plant_id=plant.id),
                    ),
                ),
            ),
        )


async def attach_batch(
    batch: PhotoBatch,
    plant_id: PlantId,
    *,
    actor: Actor,
    ctx: ScreenContext,
    deps: BotDeps,
    nav: Navigator,
    out: TelegramOut,
    state: FSMContext,
) -> None:
    """Put every photo of the batch on the plant's timeline (a redelivered part adds nothing)."""
    ids: list[int] = []
    try:
        async with nav.working("upload_photo"):
            for message in batch.messages:
                found = photo_part(message)
                if found is None:
                    continue
                raw = await fetch_file(out, message, found[0])
                att = await deps.photos.add(
                    actor,
                    plant_id,
                    raw,
                    source=PhotoSource.timeline,
                    operation_id=photo_op_id(message, found[1]),
                    album_id=batch.media_group_id,
                )
                ids.append(int(att.id))
    except (ValidationFailed, PhotoFetchFailed) as exc:
        await nav.refresh(notice=photo_failure_line(exc, ctx.lang))
        return
    if ids:
        await set_marker(state, "np", str(plant_id), {"at": ctx.now.isoformat(), "ids": ids})
    await nav.refresh()


class PhotosScreen(Screen[PagedPlantParams]):
    name = "photos"
    code = "pp"
    params_model = PagedPlantParams

    def __init__(self, container: Container) -> None:
        self._c = container
        self._flows = FlowStore(container)

    async def on_open(self, ctx: ScreenContext, params: PagedPlantParams) -> None:
        """A fresh open starts clean: an unanswered "Delete this photo?" is not asked again."""
        await self._flows.drop_marker(ctx.chat_id, "dp", "att")

    async def render(self, ctx: ScreenContext, params: PagedPlantParams) -> View:
        deps = ctx.deps
        lang = ctx.lang
        reg = registry_of(self._c)
        plant = await deps.inventory.plant(params.plant_id)
        head = f"📷 <b>{esc(plant.nickname)}</b>"
        add = (
            screen_button(
                reg, COPY.t(lang, "photo.new_btn"), "new_photo", PlantParams(plant_id=plant.id)
            ),
        )
        attachments = await deps.photos.attachments(plant.id, limit=PHOTOS_ALL)
        if not attachments:
            return View(text=f"{head}\n{COPY.t(lang, 'photo.none')}", rows=(add,))
        page = paginate(attachments, params.page, PHOTOS_PER_PAGE)
        att = page.items[0]
        data = await self._flows.data(ctx.chat_id)
        if markers(data, "dp").get("att") == int(att.id):
            return View(
                text=f"{head}\n{COPY.t(lang, 'photo.delete_ask')}",
                rows=(
                    (
                        Button(
                            label=COPY.t(lang, "photo.delete_yes"),
                            intent=ButtonIntent.destructive,
                            callback_data=PhCb(act="yes", attachment_id=int(att.id)).pack(),
                        ),
                        Button(
                            label=COPY.t(lang, "photo.keep"),
                            callback_data=PhCb(act="keep", attachment_id=int(att.id)).pack(),
                        ),
                    ),
                ),
            )
        zone = ZoneInfo(await deps.household.time_zone())
        who = await member_name(deps, att.uploader_id, lang)
        when = fmt_date(lang, att.attached_at.astimezone(zone).date())
        caption = COPY.t(
            lang,
            "photo.caption",
            head=head,
            n=page.page + 1,
            total=page.total,
            when=when,
            who=esc(who),
            source=COPY.t(lang, f"source.{att.source.value}"),
        )
        stored = await deps.photos.stored(att.id, PhotoSize.px1568)
        plant_id = plant.id
        rows: list[tuple[Button, ...]] = []
        nav_row = page_row(
            page,
            lambda n: PhPageCb(plant_id=plant_id, page=n).pack(),
            lang,
        )
        if nav_row:
            rows.append(nav_row)
        if await deps.photos.can_delete(ctx.actor, att.id):
            rows.append(
                (
                    Button(
                        label=COPY.t(lang, "photo.delete"),
                        intent=ButtonIntent.destructive,
                        callback_data=PhCb(act="del", attachment_id=int(att.id)).pack(),
                    ),
                )
            )
        rows.append(add)
        return View(
            text=caption,
            photo=PhotoRef(data=stored.data, filename="plant.jpg"),
            rows=tuple(rows),
        )


def build_router() -> Any:
    router = make_router("plants_photos")

    @router.callback_query(PhCb.filter())
    async def on_photo(
        query: CallbackQuery,
        callback_data: PhCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        att_id = AttachmentId(callback_data.attachment_id)
        if callback_data.act == "del":
            if not await deps.photos.can_delete(actor, att_id):
                await nav.refresh(notice=COPY.t(ctx.lang, "line.not_allowed"))
                return
            await set_marker(state, "dp", "att", callback_data.attachment_id)
        else:
            if callback_data.act == "yes":
                try:
                    await deps.photos.delete(actor, att_id)  # the service decides who may
                except PermissionDenied:
                    await set_marker(state, "dp", "att", None)
                    await nav.refresh(notice=COPY.t(ctx.lang, "line.not_allowed"))
                    return
            await set_marker(state, "dp", "att", None)
        await nav.refresh()

    @router.callback_query(PhPageCb.filter())
    async def on_page(
        query: CallbackQuery, callback_data: PhPageCb, nav: Navigator, state: FSMContext
    ) -> None:
        await set_marker(state, "dp", "att", None)  # leaving the photo drops its confirmation
        await nav.open(
            "photos", PagedPlantParams(plant_id=callback_data.plant_id, page=callback_data.page)
        )

    return router
