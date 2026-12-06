"""Lean intake: Add plant by photo, by a typed name, or "same as the last plant" (brief step 1)."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants.callbacks import AddCb, TriCb
from plantnurse.bot.plants.common import (
    FlowStore,
    PhotoFetchFailed,
    fetch_file,
    make_router,
    photo_failure_line,
    photo_op_id,
    photo_part,
)
from plantnurse.bot.plants.constants import CANCEL_LABEL, IDENTIFY_MAX_PHOTOS, NOT_A_PHOTO_LINE
from plantnurse.bot.plants.states import AddStates
from plantnurse.bot.ui.nav import Navigator
from plantnurse.bot.ui.out import TelegramOut
from plantnurse.bot.ui.text import esc
from plantnurse.container import Container
from plantnurse.domain.actor import Actor
from plantnurse.domain.bot_framework import (
    BotDeps,
    Button,
    ButtonIntent,
    NoParams,
    PhotoBatch,
    PlantParams,
    Screen,
    ScreenContext,
    View,
)
from plantnurse.domain.enums import PhotoSource
from plantnurse.domain.errors import AIError, ValidationFailed
from plantnurse.domain.ids import AttachmentId, RoomId, SpeciesKey
from plantnurse.domain.services import NewPlant, Plant

logger = logging.getLogger(__name__)
GROUP = "AddStates"


def _cb(act: str, ref_id: int = 0) -> str:
    return AddCb(act=act, ref_id=ref_id).pack()


def _cancel() -> tuple[Button, ...]:
    return (Button(label=CANCEL_LABEL, callback_data=_cb("cancel")),)


class AddPlantScreen(Screen[NoParams]):
    name = "add_plant"
    code = "pa"
    params_model = NoParams

    def __init__(self, container: Container) -> None:
        self._flows = FlowStore(container)

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        head = "🌱 <b>Add a plant</b>"
        if step is None:
            return View(
                text=(
                    f"{head}\nSend a photo, or up to ten in one album for one plant, "
                    "and I will try to tell what it is."
                ),
                rows=(
                    (Button(label="📝 Add without a photo", callback_data=_cb("nophoto")),),
                    _cancel(),
                ),
            )
        if step == "busy":
            return View(text=f"{head}\nLooking at your photos…", rows=(_cancel(),))
        if step == "pick":
            return self._pick(head, data)
        if step == "cands":
            return self._cands(head, data)
        if step == "typing":
            return View(text=f"{head}\nType the plant's name.", rows=(_cancel(),))
        if step == "room":
            return await self._room(ctx, head, data)
        return await self._done(ctx, head, data)

    @staticmethod
    def _pick(head: str, data: dict[str, Any]) -> View:
        chosen: list[int] = data.get("pick", [])
        atts: list[int] = data.get("atts", [])
        buttons = tuple(
            Button(
                label=f"{'✅' if a in chosen else '📷'} {i}",
                callback_data=_cb("pick", a),
            )
            for i, a in enumerate(atts, start=1)
        )
        rows = [buttons[i : i + 5] for i in range(0, len(buttons), 5)]
        if chosen:
            rows.append(
                (
                    Button(
                        label=f"Identify with {len(chosen)}",
                        intent=ButtonIntent.main,
                        callback_data=_cb("go"),
                    ),
                )
            )
        text = (
            f"{head}\nYou sent {len(atts)} photos. Pick up to {IDENTIFY_MAX_PHOTOS} that show the "
            "plant best; all of them are kept."
        )
        return View(text=text, rows=(*rows, _cancel()))

    @staticmethod
    def _cands(head: str, data: dict[str, Any]) -> View:
        lines = [head]
        rows: list[tuple[Button, ...]] = []
        if data.get("unavailable"):
            lines.append("I cannot identify plants right now.")
            rows.append((Button(label="⌨ Type the name instead", callback_data=_cb("name")),))
            if data.get("atts"):
                rows.append((Button(label="🔁 Try again", callback_data=_cb("retry")),))
        else:
            cands: list[dict[str, Any]] = data.get("cands", [])
            if cands:
                lines.append("Is it one of these? These are guesses, not facts.")
                for cand in cands:
                    label = f"{cand['common'] or cand['sci']} · {round(cand['conf'] * 100)}%"
                    rows.append((Button(label=label, callback_data=_cb("cand", cand["id"])),))
                rows.append(
                    (Button(label="None of these (type a name)", callback_data=_cb("none")),)
                )
            else:
                lines.append("I could not tell what this is.")
                if data.get("advice"):
                    lines.append(esc(data["advice"]))
                rows.append((Button(label="⌨ Type the name", callback_data=_cb("none")),))
            rows.append((Button(label="Not sure yet", callback_data=_cb("unsure")),))
        if data.get("problems"):
            lines.append("⚠️ I can see signs of trouble in the photo.")
        return View(text="\n".join(lines), rows=(*rows, _cancel()))

    @staticmethod
    async def _room(ctx: ScreenContext, head: str, data: dict[str, Any]) -> View:
        deps = ctx.deps
        species = data.get("species")
        what = esc(species["name"]) if species and species.get("name") else "this plant"
        rooms = await deps.inventory.rooms()
        if not rooms:
            return View(
                text=f"{head}\nThere is no room yet. Ask the admin to add one under Rooms.",
                rows=(_cancel(),),
            )
        rows: list[tuple[Button, ...]] = []
        last = (
            await deps.inventory.last_plant_defaults(ctx.actor.member_id)
            if ctx.actor.member_id is not None
            else None
        )
        if last is not None:
            rows.append((Button(label="↩ Same as the last plant", callback_data=_cb("last")),))
        rows += [
            (Button(label=room.name, callback_data=_cb("room", int(room.id))),) for room in rooms
        ]
        return View(text=f"{head}\nWhere does {what} live?", rows=(*rows, _cancel()))

    @staticmethod
    async def _done(ctx: ScreenContext, head: str, data: dict[str, Any]) -> View:
        plant = await ctx.deps.inventory.plant(data["plant_id"])
        lines = [f"{head}\n✅ Added <b>{esc(plant.nickname)}</b>."]
        rows: list[tuple[Button, ...]] = []
        if data.get("problems"):
            lines.append("⚠️ I saw signs of trouble in the photo. Want a closer look?")
            rows.append(
                (
                    Button(
                        label="🩺 Triage",
                        intent=ButtonIntent.main,
                        callback_data=TriCb(act="start", plant_id=plant.id).pack(),
                    ),
                )
            )
        rows.append((Button(label="🪴 Open plant", callback_data=_cb("open", int(plant.id))),))
        rows.append((Button(label="🌱 Add several", callback_data=_cb("more")),))
        rows.append((Button(label="Done", callback_data=_cb("cancel")),))
        return View(text="\n".join(lines), rows=tuple(rows))


async def ingest(
    batch: PhotoBatch,
    *,
    actor: Actor,
    deps: BotDeps,
    nav: Navigator,
    out: TelegramOut,
    state: FSMContext,
) -> None:
    """Store a batch of photos as unlinked uploads, then identify (or let the member pick three)."""
    parts = [(m, found) for m in batch.messages if (found := photo_part(m)) is not None]
    if not parts:
        await nav.refresh(notice=NOT_A_PHOTO_LINE)
        return
    ops = [photo_op_id(m, found[1]) for m, found in parts]
    data = await state.get_data()
    seen: list[str] = list(data.get("seen", []))
    if set(ops) <= set(seen):
        return  # an update delivered twice: it was handled
    await state.set_data({"seen": [*seen, *ops], "caption": batch.caption})
    await state.set_state(AddStates.busy)
    await nav.open("add_plant")
    ids: list[int] = []
    try:
        async with nav.working():
            for (message, (file_id, _unique)), op in zip(parts, ops, strict=True):
                raw = await fetch_file(out, message, file_id)
                att = await deps.photos.add(
                    actor,
                    None,
                    raw,
                    source=PhotoSource.identification,
                    operation_id=op,
                    album_id=batch.media_group_id,
                )
                ids.append(int(att.id))
            many = len(ids) > IDENTIFY_MAX_PHOTOS
            await state.update_data(atts=ids, pick=[] if many else ids)
            if not many:
                await _identify(actor, deps, state, ids)
    except (ValidationFailed, PhotoFetchFailed) as exc:
        await state.set_state(None)
        await state.set_data({"seen": [*seen, *ops]})
        await nav.refresh(notice=photo_failure_line(exc))
        return
    await state.set_state(AddStates.pick if len(ids) > IDENTIFY_MAX_PHOTOS else AddStates.cands)
    await nav.refresh()


async def _identify(actor: Actor, deps: BotDeps, state: FSMContext, ids: list[int]) -> None:
    """Ask for identification of up to three photos; the outcome goes into the flow data."""
    data = await state.get_data()
    try:
        ident = await deps.intelligence.identify(
            tuple(AttachmentId(a) for a in ids[:IDENTIFY_MAX_PHOTOS]), actor, data.get("caption")
        )
    except AIError:
        await state.update_data(unavailable=True, cands=[], problems=False, advice=None)
        return
    cands = [
        {
            "id": i,
            "key": str(c.species_key),
            "sci": c.scientific_name,
            "common": c.common_name,
            "conf": c.confidence,
        }
        for i, c in enumerate(ident.candidates, start=1)
    ]
    await state.update_data(
        unavailable=False,
        cands=cands,
        problems=ident.visible_problems,
        advice=ident.photo_advice,
    )


async def _create(
    actor: Actor, deps: BotDeps, state: FSMContext, room_id: RoomId | None, *, same_as_last: bool
) -> Plant | None:
    data = await state.get_data()
    species = data.get("species") or {}
    defaults = None
    if same_as_last and actor.member_id is not None:
        defaults = await deps.inventory.last_plant_defaults(actor.member_id)
        if defaults is None:
            return None
        room_id = defaults.room_id
    assert room_id is not None
    fields: dict[str, Any] = {}
    if defaults is not None:
        fields = {
            "medium": defaults.medium,
            "pot_size": defaults.pot_size,
            "pot_material": defaults.pot_material,
            "drainage": defaults.drainage,
        }
    plant = await deps.inventory.create_plant(
        actor,
        NewPlant(
            room_id=room_id,
            species_key=SpeciesKey(species["key"]) if species.get("key") else None,
            species_name=species.get("name"),
            species_confidence=species.get("conf"),
            **fields,
        ),
    )
    atts = [AttachmentId(a) for a in data.get("atts", [])]
    if atts:
        await deps.photos.link(actor, tuple(atts), plant.id)
    await state.update_data(plant_id=int(plant.id))
    await state.set_state(AddStates.done)
    return plant


def build_router() -> Any:
    router = make_router("plants_intake")

    @router.callback_query(AddCb.filter())
    async def on_add(
        query: CallbackQuery,
        callback_data: AddCb,
        actor: Actor,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        act, ref = callback_data.act, callback_data.ref_id
        data = await state.get_data()
        raw = await state.get_state() or ""
        step = raw.split(":", 1)[1] if raw.startswith(f"{GROUP}:") else None
        if act == "cancel":
            await state.clear()
            await nav.back()
        elif act == "nophoto" and step is None:
            await state.set_data({**data, "atts": []})
            await state.set_state(AddStates.typing)
            await nav.refresh()
        elif act == "pick" and step == "pick":
            chosen: list[int] = [a for a in data.get("pick", []) if a != ref]
            if ref in data.get("atts", []) and ref not in data.get("pick", []):
                chosen = [*chosen, ref][:IDENTIFY_MAX_PHOTOS]
            await state.update_data(pick=chosen)
            await nav.refresh()
        elif act in ("go", "retry") and step in ("pick", "cands"):
            ids = data.get("pick") or data.get("atts") or []
            await state.set_state(AddStates.busy)
            await nav.open("add_plant")
            async with nav.working():
                await _identify(actor, deps, state, ids)
            await state.set_state(AddStates.cands)
            await nav.refresh()
        elif act == "cand" and step == "cands":
            cand = next((c for c in data.get("cands", []) if c["id"] == ref), None)
            if cand is None:
                await nav.refresh()
                return
            await state.update_data(
                species={
                    "key": cand["key"],
                    "name": cand["common"] or cand["sci"],
                    "conf": cand["conf"],
                }
            )
            await state.set_state(AddStates.room)
            await nav.refresh()
        elif act in ("none", "name") and step == "cands":
            await state.set_state(AddStates.typing)
            await nav.refresh()
        elif act == "unsure" and step == "cands":
            await state.update_data(species=None)
            await state.set_state(AddStates.room)
            await nav.refresh()
        elif act in ("room", "last") and step == "room":
            plant = await _create(
                actor,
                deps,
                state,
                RoomId(ref) if act == "room" else None,
                same_as_last=act == "last",
            )
            if plant is None:
                await nav.refresh()
                return
            await nav.refresh()
        elif act == "more" and step == "done":
            await state.set_data({"seen": data.get("seen", [])})
            await state.set_state(None)
            await nav.refresh()
        elif act == "open" and step == "done":
            plant_id = data["plant_id"]
            await state.clear()
            await nav.open("plant_card", PlantParams(plant_id=plant_id))
        else:
            await nav.refresh()

    @router.message(AddStates.typing, F.text)
    async def on_name(
        message: Message,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        name = (message.text or "").strip()
        if not name:
            await nav.refresh(notice="Please type a name.")
            return
        key: SpeciesKey | None = None
        try:
            key = await deps.species.resolve(name)
        except AIError:
            logger.info("species lookup unavailable")
        await state.update_data(
            species={"key": None if key is None else str(key), "name": name, "conf": None}
        )
        await state.set_state(AddStates.room)
        await nav.refresh()

    return router
