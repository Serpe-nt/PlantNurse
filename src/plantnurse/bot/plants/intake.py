"""Lean intake: Add plant by photo, by a typed name, or "same as the last plant" (brief step 1)."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from plantnurse.bot.plants import lazy
from plantnurse.bot.plants.callbacks import AddCb, TriCb
from plantnurse.bot.plants.common import (
    FlowStore,
    PhotoFetchFailed,
    clear_flow,
    fetch_file,
    make_router,
    photo_failure_line,
    photo_op_id,
    photo_part,
    shown,
    typed_name,
)
from plantnurse.bot.plants.constants import IDENTIFY_MAX_PHOTOS, NAME_MAX
from plantnurse.bot.plants.copy import COPY
from plantnurse.bot.plants.states import AddStates
from plantnurse.bot.screens.plant_card import mark_card_opened
from plantnurse.bot.ui.copy import COPY as UI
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
from plantnurse.domain.enums import Language, LazyFact, PhotoSource
from plantnurse.domain.errors import AIError, NotFound, ValidationFailed
from plantnurse.domain.ids import AttachmentId, PlantId, RoomId, SpeciesKey
from plantnurse.domain.services import NewPlant, Plant

logger = logging.getLogger(__name__)
GROUP = "AddStates"
SOURCE_SUFFIX = {"both": "add.src_both", "plantnet": "add.src_plantnet"}  # catalog keys by source


def _cb(act: str, ref_id: int = 0) -> str:
    return AddCb(act=act, ref_id=ref_id).pack()


def _cancel(lang: Language) -> tuple[Button, ...]:
    return (Button(label=UI.t(lang, "nav.cancel"), callback_data=_cb("cancel")),)


async def _plantnet_line(ctx: ScreenContext, data: dict[str, Any]) -> str | None:
    """Whether Pl@ntNet took part; said only when the household has it on and a key is set."""
    if not ctx.deps.settings.has_plantnet_key:
        return None
    if not (await ctx.deps.household.settings()).plantnet_on:
        return None
    return COPY.t(
        ctx.lang, "add.plantnet_asked" if data.get("consulted") else "add.plantnet_silent"
    )


class AddPlantScreen(Screen[NoParams]):
    name = "add_plant"
    code = "pa"
    params_model = NoParams
    reopen_arrives = True  # the bottom row's Add plant on a result screen starts a new one

    def __init__(self, container: Container) -> None:
        self._flows = FlowStore(container)

    async def on_open(self, ctx: ScreenContext, params: NoParams) -> None:
        """Arriving from another screen starts afresh: an old result screen's flow is over."""
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        if step == "done" and data.get("shown"):  # shown: the result was on screen before
            await self._flows.reset(ctx.chat_id)

    async def render(self, ctx: ScreenContext, params: NoParams) -> View:
        step, data = await self._flows.step(ctx.chat_id, GROUP)
        lang = ctx.lang
        head = COPY.t(lang, "add.head")
        if step == "busy":
            return View(text=f"{head}\n{COPY.t(lang, 'add.busy')}", rows=(_cancel(lang),))
        if step == "pick":
            return self._pick(lang, head, data)
        if step == "cands":
            return await self._cands(ctx, head, data)
        if step == "typing":
            return View(text=f"{head}\n{COPY.t(lang, 'add.typing')}", rows=(_cancel(lang),))
        if step == "room":
            return await self._room(ctx, head, data)
        if step == "done":
            return await self._done(ctx, head, data)
        return View(
            text=f"{head}\n{COPY.t(lang, 'add.start')}",
            rows=(
                (Button(label=COPY.t(lang, "add.no_photo"), callback_data=_cb("nophoto")),),
                _cancel(lang),
            ),
        )

    @staticmethod
    def _pick(lang: Language, head: str, data: dict[str, Any]) -> View:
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
                        label=COPY.t(lang, "add.identify_with", count=len(chosen)),
                        intent=ButtonIntent.main,
                        callback_data=_cb("go"),
                    ),
                )
            )
        text = f"{head}\n{COPY.n(lang, 'add.pick', len(atts), max=IDENTIFY_MAX_PHOTOS)}"
        return View(text=text, rows=(*rows, _cancel(lang)))

    @staticmethod
    async def _cands(ctx: ScreenContext, head: str, data: dict[str, Any]) -> View:
        lang = ctx.lang
        lines = [head]
        rows: list[tuple[Button, ...]] = []
        if data.get("unavailable"):
            lines.append(COPY.t(lang, "add.cannot_identify"))
            rows.append(
                (Button(label=COPY.t(lang, "add.type_instead"), callback_data=_cb("name")),)
            )
            if data.get("atts"):
                rows.append((Button(label=COPY.t(lang, "add.retry"), callback_data=_cb("retry")),))
        else:
            cands: list[dict[str, Any]] = data.get("cands", [])
            if cands:
                lines.append(COPY.t(lang, "add.guesses"))
                # the common names are model-written English: shown in the reader's language, stored as they are
                named = iter(
                    await shown(ctx.deps, lang, *(c["common"] for c in cands if c["common"]))
                )
                for cand in cands:
                    common = next(named) if cand["common"] else None
                    label = common or cand["sci"]
                    if (
                        cand.get("src") != "plantnet"
                    ):  # Pl@ntNet's score is on its own scale: never shown as a percentage
                        label += f" · {round(cand['conf'] * 100)}%"
                    if suffix := SOURCE_SUFFIX.get(cand.get("src", "")):
                        label += COPY.t(lang, suffix)
                    rows.append((Button(label=label, callback_data=_cb("cand", cand["id"])),))
                if line := await _plantnet_line(ctx, data):
                    lines.append(line)
                rows.append(
                    (Button(label=COPY.t(lang, "add.none_of_these"), callback_data=_cb("none")),)
                )
            else:
                lines.append(COPY.t(lang, "add.could_not_tell"))
                if data.get("advice"):
                    lines.append(esc((await shown(ctx.deps, lang, data["advice"]))[0]))
                rows.append(
                    (Button(label=COPY.t(lang, "add.type_name"), callback_data=_cb("none")),)
                )
            rows.append((Button(label=COPY.t(lang, "add.not_sure"), callback_data=_cb("unsure")),))
        if data.get("problems"):
            lines.append(COPY.t(lang, "add.trouble"))
        return View(text="\n".join(lines), rows=(*rows, _cancel(lang)))

    @staticmethod
    async def _room(ctx: ScreenContext, head: str, data: dict[str, Any]) -> View:
        deps = ctx.deps
        lang = ctx.lang
        species = data.get("species")
        rooms = await deps.inventory.rooms()
        if not rooms:
            return View(
                text=f"{head}\n{COPY.t(lang, 'add.no_room')}",
                rows=(_cancel(lang),),
            )
        rows: list[tuple[Button, ...]] = []
        last = (
            await deps.inventory.last_plant_defaults(ctx.actor.member_id)
            if ctx.actor.member_id is not None
            else None
        )
        if last is not None:
            rows.append(
                (Button(label=COPY.t(lang, "add.same_as_last"), callback_data=_cb("last")),)
            )
        rows += [
            (Button(label=room.name, callback_data=_cb("room", int(room.id))),) for room in rooms
        ]
        if species and species.get("name"):
            where = COPY.t(lang, "add.where", what=esc(species["name"]))
        else:
            where = COPY.t(lang, "add.where_plain")
        return View(text=f"{head}\n{where}", rows=(*rows, _cancel(lang)))

    @staticmethod
    async def _done(ctx: ScreenContext, head: str, data: dict[str, Any]) -> View:
        deps = ctx.deps
        lang = ctx.lang
        plant = await deps.inventory.plant(data["plant_id"])
        lines = [f"{head}\n{COPY.t(lang, 'add.added', name=esc(plant.nickname))}"]
        if await deps.inventory.next_missing_fact(plant.id) is not None:
            lines.append(COPY.t(lang, "add.ask_rest"))
        rows: list[tuple[Button, ...]] = []
        if data.get("problems"):
            lines.append(COPY.t(lang, "add.trouble_done"))
            rows.append(
                (
                    Button(
                        label=COPY.t(lang, "log.triage"),
                        intent=ButtonIntent.main,
                        callback_data=TriCb(act="start", plant_id=plant.id).pack(),
                    ),
                )
            )
        rows.append(
            (
                Button(
                    label=COPY.t(lang, "add.open_plant"), callback_data=_cb("open", int(plant.id))
                ),
            )
        )
        rows.append((Button(label=COPY.t(lang, "add.several"), callback_data=_cb("more")),))
        rows.append((Button(label=COPY.t(lang, "add.done"), callback_data=_cb("cancel")),))
        return View(text="\n".join(lines), rows=tuple(rows))


async def ingest(
    batch: PhotoBatch,
    *,
    actor: Actor,
    deps: BotDeps,
    nav: Navigator,
    out: TelegramOut,
    state: FSMContext,
    lang: Language,
) -> None:
    """Store a batch of photos as unlinked uploads, then identify (or let the member pick three)."""
    parts = [(m, found) for m in batch.messages if (found := photo_part(m)) is not None]
    if not parts:
        await nav.refresh(notice=COPY.t(lang, "line.not_a_photo"))
        return
    ops = [photo_op_id(m, found[1]) for m, found in parts]
    data = await state.get_data()
    seen: list[str] = list(data.get("seen", []))
    if set(ops) <= set(seen):
        return  # an update delivered twice: it was handled
    await clear_flow(state, seen=[*seen, *ops], caption=batch.caption)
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
            if await state.get_state() != AddStates.busy.state:
                return  # Cancel was tapped while the photos were fetched
            many = len(ids) > IDENTIFY_MAX_PHOTOS
            await state.update_data(atts=ids, pick=[] if many else ids)
            if not many:
                await _identify(actor, deps, state, ids)
            if await state.get_state() != AddStates.busy.state:
                return  # Cancel was tapped while identification ran: leave the flow closed
    except (ValidationFailed, PhotoFetchFailed) as exc:
        if await state.get_state() != AddStates.busy.state:
            return
        await clear_flow(state, seen=[*seen, *ops])
        await nav.refresh(notice=photo_failure_line(exc, lang))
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
        await state.update_data(
            unavailable=True, cands=[], problems=False, advice=None, consulted=False
        )
        return
    cands = [
        {
            "id": i,
            "key": str(c.species_key),
            "sci": c.scientific_name,
            "common": c.common_name,
            "conf": c.confidence,
            "src": c.source,
        }
        for i, c in enumerate(ident.candidates, start=1)
    ]
    await state.update_data(
        unavailable=False,
        cands=cands,
        problems=ident.visible_problems,
        advice=ident.photo_advice,
        consulted=ident.plantnet_consulted,
    )


async def _create(
    actor: Actor, deps: BotDeps, state: FSMContext, room_id: RoomId | None, *, same_as_last: bool
) -> Plant | None:
    data = await state.get_data()
    species = data.get("species") or {}
    plant = await _saved(deps, data)
    if plant is None:
        plant = await _save_new(actor, deps, state, data, room_id, same_as_last=same_as_last)
        if plant is None:
            return None
        atts = [AttachmentId(a) for a in data.get("atts", [])]
        if atts:
            try:
                await deps.photos.link(actor, tuple(atts), plant.id)
            except (
                NotFound
            ):  # an upload left too long was removed (services.md Photos rule 4): the plant stays
                logger.info("intake photos gone before linking", extra={"plant_id": int(plant.id)})
    if species.get("confirmed"):
        # a name the member typed is their own word, as in Edit > Species (NewPlant carries no flag)
        key = SpeciesKey(species["key"]) if species.get("key") else None
        plant = await deps.inventory.set_species(
            actor, plant.id, key, species.get("name"), None, confirmed=True
        )
    return plant


async def _saved(deps: BotDeps, data: dict[str, Any]) -> Plant | None:
    """The plant this flow already saved, when a repeat tap comes after a failure below the save."""
    if data.get("plant_id") is None:
        return None
    try:
        return await deps.inventory.plant(PlantId(data["plant_id"]))
    except NotFound:
        return None


async def _save_new(
    actor: Actor,
    deps: BotDeps,
    state: FSMContext,
    data: dict[str, Any],
    room_id: RoomId | None,
    *,
    same_as_last: bool,
) -> Plant | None:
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
            "pot_diameter_cm": defaults.pot_diameter_cm,
            "pot_height_cm": defaults.pot_height_cm,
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
    await state.update_data(
        plant_id=int(plant.id)
    )  # the plant exists now: a failure below must not make a second
    return plant


def build_router(container: Container) -> Any:
    router = make_router("plants_intake")

    @router.callback_query(AddCb.filter())
    async def on_add(
        query: CallbackQuery,
        callback_data: AddCb,
        actor: Actor,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        act, ref = callback_data.act, callback_data.ref_id
        data = await state.get_data()
        raw = await state.get_state() or ""
        step = raw.split(":", 1)[1] if raw.startswith(f"{GROUP}:") else None
        if act == "cancel":
            await clear_flow(state)
            await nav.back()
        elif act == "nophoto" and step is None:
            await state.set_data({**data, "atts": [], "plant_id": None})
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
            try:
                async with nav.working():
                    await _identify(actor, deps, state, ids)
            except NotFound:  # the unlinked uploads aged out (services.md Photos rule 4)
                await clear_flow(state, seen=data.get("seen", []))
                await nav.refresh(notice=COPY.t(ctx.lang, "line.fetch_failed"))
                return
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
                    # Pl@ntNet's score is on its own scale: it is not shown as "% sure"
                    "conf": None if cand.get("src") == "plantnet" else cand["conf"],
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
            # same as the last plant already answers the pot and the medium
            done = [LazyFact.pot.value, LazyFact.medium.value] if act == "last" else []
            await lazy.continue_add(
                container,
                deps,
                nav,
                state,
                plant.id,
                {"done": done, "problems": bool(data.get("problems"))},
                notice=COPY.t(ctx.lang, "add.notice", name=plant.nickname),
            )
        elif act == "more" and step == "done":
            await clear_flow(state, seen=data.get("seen", []))
            await nav.refresh()
        elif act == "open" and step == "done":
            plant_id = PlantId(data["plant_id"])
            await clear_flow(state)
            await mark_card_opened(
                container, deps, plant_id
            )  # the card must not jump into a question
            await nav.open("plant_card", PlantParams(plant_id=plant_id))
        else:
            await nav.refresh()

    @router.message(AddStates.typing, F.text)
    async def on_name(
        message: Message,
        ctx: ScreenContext,
        deps: BotDeps,
        nav: Navigator,
        state: FSMContext,
    ) -> None:
        name = typed_name(message.text)
        if not name:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.unknown_name"))
            return
        if len(name) > NAME_MAX:
            await nav.refresh(notice=COPY.t(ctx.lang, "line.name_too_long"))
            return
        key: SpeciesKey | None = None
        try:
            key = await deps.species.resolve(name)
        except AIError:
            logger.info("species lookup unavailable")
        await state.update_data(
            species={
                "key": None if key is None else str(key),
                "name": name,
                "conf": None,
                "confirmed": True,  # the member's own words, as in Edit > Species
            }
        )
        await state.set_state(AddStates.room)
        await nav.refresh()

    return router
