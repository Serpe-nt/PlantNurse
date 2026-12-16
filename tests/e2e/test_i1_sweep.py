"""I1 end to end: the Ukrainian sweep with the real packages (i18n.md section 8 rule 3).

One household in which every state that makes text is live on the morning of Fri 1 Jan 2027: a hold, an
alert, open standing risks, a pest protocol, a recovery episode with a plan, an upgrade suggestion, a monthly
report and its notice, a check wording with the gnat note, a room pattern, estimates, a weather notice, a
cadence question, a claim and a snooze. Anna (helper) and Alex (admin) both read it in Ukrainian: everything the
bot sent them, every screen they can open and the four images are checked for words in Latin letters (names, units, "OK" and codes aside).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta

import pytest
from pydantic import BaseModel

import plantnurse.render.service as render_service
from plantnurse.bot.chat.callbacks import AskCb
from plantnurse.bot.plants.callbacks import RescueCb
from plantnurse.domain.actor import SYSTEM
from plantnurse.domain.care_advisor import CareAdvisor
from plantnurse.domain.engine import Engine
from plantnurse.domain.enums import (
    CheckKind,
    ClaimState,
    Language,
    PestType,
    ReadingLevel,
    RenderKind,
    RescueState,
    SymptomKind,
    TaskKind,
    TaskState,
    UrgentAlertKind,
)
from plantnurse.domain.ids import PlantId, RoomId
from plantnurse.domain.nudges import FrostPayload, UrgentAlerts
from plantnurse.domain.render import Render, RenderResult
from plantnurse.engine.care_windows.cadence import Cadences
from plantnurse.render.layout import Spec
from tests.e2e.care_nudges.helpers_2 import (
    jump_to,
    open_items,
    page_with,
    pid,
    read,
    seed_healthy,
    water,
    world,
)
from tests.e2e.care_nudges.test_m_pests import MITES
from tests.e2e.harness import Harness, HarnessError
from tests.e2e.lang_helpers import CRAWL_LIMIT, crawl, latin_offenders, sent_to, shown
from tests.e2e.system.helpers_1 import requests_of
from tests.e2e.system.helpers_2 import utf16
from tests.e2e.system.test_h_two_person_run import script_ai
from tests.e2e.test_i1_languages import set_language
from tests.fakes.claude_client import ok
from tests.fakes.factories_edges import rescue_output
from tests.fakes.household import CANONICAL_HOUSEHOLD

JAN1 = date(2027, 1, 1)
MESSAGE_LIMIT, CAPTION_LIMIT = 4096, 1024
Factory = Callable[..., AbstractAsyncContextManager[Harness]]


async def day(h: Harness, when: date, hour: int = 7) -> None:
    """The morning of that day: the jobs of the day have run by 07:00."""
    await jump_to(h, h.local(when, 5, 59))
    await h.advance_to(h.local(when, hour, 0))


async def test_every_state_in_one_household_reads_in_ukrainian(
    e2e_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    drawn: list[tuple[RenderKind, Language, Spec]] = []
    real_build = render_service.build_spec

    def spy(kind: RenderKind, data: BaseModel, lang: Language = Language.en) -> Spec:
        spec = real_build(kind, data, lang)
        drawn.append((kind, lang, spec))  # the layout of every image the real render draws
        return spec

    monkeypatch.setattr(render_service, "build_spec", spy)
    keys = [p.key for p in CANONICAL_HOUSEHOLD.plants]
    async with world(e2e_factory, keys) as h:
        alex, anna = h.alex, h.anna
        advisor, engine = h.container.get(CareAdvisor), h.container.get(Engine)
        admin = await h.admin_actor()
        await set_language(h, "anna", Language.uk)
        await set_language(
            h, "alex", Language.uk
        )  # the admin sees the screens the helper never does
        h.ai.script(
            "chat", ok("Імовірно, листю бракує світла."), repeat=True
        )  # before script_ai's own
        script_ai(h)
        h.ai.script("rescue_plan", ok(rescue_output()), repeat=True)
        for key in ("monstera", "rosemary", "pelargonium", "sansevieria"):
            await seed_healthy(h, key)

        # Tue 1 Dec: the critical calathea gets a rescue plan (the AI is up for these two hours)
        h.ai.available()
        await h.advance_by(timedelta(hours=2))
        h.ai.unavailable()
        episode = await advisor.recovery_episode(pid(h, "calathea"))
        assert episode is not None and episode.rescue is RescueState.received

        # Wed 2 Dec: the monstera's watering is within its window, so Anna puts it off a day
        await jump_to(h, h.local(date(2026, 12, 2), 5, 59))
        await h.advance_to(h.local(date(2026, 12, 2), 8, 5))
        page = await page_with(h, anna, date(2026, 12, 2), "Monstera", "полити")
        await anna.tap_item(page, "Monstera", "полити")
        await anna.tap(page, "Відкласти на завтра")

        # December: growth, a symptom and growth again on a stressed plant earn it an upgrade suggestion
        pelargonium = pid(h, "pelargonium")
        await day(h, date(2026, 12, 16))
        await h.services.health.record_growth(admin, pelargonium)
        await h.services.health.record_symptom(admin, pelargonium, SymptomKind.drooping)
        await day(h, date(2026, 12, 22))
        await h.services.health.record_growth(admin, pelargonium)
        await day(h, date(2026, 12, 31))
        suggestion = await advisor.upgrade_suggestion(pelargonium, lang=Language.uk)
        assert suggestion is not None

        # Fri 1 Jan, before the morning: the other states are arranged
        await jump_to(h, h.local(JAN1, 5, 59))
        fern, basil, monstera = pid(h, "fern"), pid(h, "basil"), pid(h, "monstera")
        # the monstera was watered on Fri 25 Dec, so its next watering falls due today (and may be put off)
        await water(h, alex, "monstera", happened_at=h.local(date(2026, 12, 25), 7, 0))
        await h.services.health.record_diagnosis(SYSTEM, fern, MITES, analysis_id=None)
        gnats = MITES.model_copy(update={"pest_type": PestType.fungus_gnats})
        await h.services.health.record_diagnosis(SYSTEM, basil, gnats, analysis_id=None)
        for key in ("monstera", "sansevieria", "calathea"):  # signs in one room at once
            await h.services.health.record_symptom(admin, pid(h, key), SymptomKind.drooping)
        await Cadences(h.container).add_pending(fern, TaskKind.rotate, JAN1)
        await h.container.get(UrgentAlerts).raise_alert(
            "frost:i1",
            UrgentAlertKind.frost,
            (pelargonium,),
            FrostPayload(
                forecast_min_c=-4.0, species_min_c=5.0, first_cold_hour=h.local(JAN1, 23, 0)
            ),
        )
        await h.advance_to(h.local(JAN1, 8, 5))

        # Anna puts the monstera's watering off a day, and says she will water another plant
        page = await page_with(h, anna, JAN1, "Monstera", "полити")
        await anna.tap_item(page, "Monstera", "полити")
        await anna.tap(page, "Відкласти на завтра")
        (watering,) = await open_items(h, "monstera", TaskKind.water)
        assert watering.state is TaskState.snoozed
        claimed_key = ""
        for key, name in (
            ("aloe", "Aloe"),
            ("basil", "Basil"),
            ("rosemary", "Rosemary"),
            ("pothos_reservoir", "Pothos"),
        ):
            try:
                page = await page_with(h, anna, JAN1, name, "полити")
            except HarnessError:
                continue
            await anna.tap_item(page, name, "полити")
            if any("Я полию" in b.text for b in anna.buttons(page)):
                await anna.tap(page, "Я полию")
                claimed_key = key
                break
            await anna.tap(page, "Назад до списку")
        assert claimed_key, "no watering item of the household can be claimed"
        # the finger test says the sansevieria is still moist: a hold
        sansevieria = pid(h, "sansevieria")
        kind = (await engine.guarded_advice(sansevieria)).check_kind or CheckKind.finger_depth
        await read(h, alex, "sansevieria", kind, ReadingLevel.moist)

        # every state is live
        assert (await engine.guarded_advice(sansevieria, lang=Language.uk)).holds
        (claimed,) = await open_items(h, claimed_key, TaskKind.water)
        assert claimed.claim is not None and claimed.claim.state is ClaimState.active
        assert (await h.services.tasks.get(watering.id)).state is TaskState.snoozed
        assert (await engine.guarded_advice(pelargonium, lang=Language.uk)).alerts
        assert await advisor.open_risks(lang=Language.uk)
        assert await advisor.active_pest_protocol(fern, lang=Language.uk)
        assert await advisor.current_plan(pid(h, "calathea"), lang=Language.uk)
        assert await advisor.upgrade_suggestion(pelargonium, lang=Language.uk)
        assert await advisor.latest_report(lang=Language.uk)
        wording_note = (await advisor.check_wording(basil, lang=Language.uk)).note
        assert wording_note
        assert await advisor.room_patterns(lang=Language.uk)
        assert await Cadences(h.container).pending()

        # Anna: the care message (a claim, a snooze), the commands, every screen she can open, a chat answer
        await anna.send_text("/today")
        await anna.send_text("/help")
        await anna.send_text("/add")
        opened = await crawl(h, anna), await crawl(h, alex)
        assert max(opened) < CRAWL_LIMIT, opened  # every reachable screen was opened
        assert (await h.services.tasks.get(claimed.id)).claim is not None
        assert (await h.services.tasks.get(watering.id)).state is TaskState.snoozed
        for member in (alex, anna):  # nothing sent, on a screen with every state on it, is too long
            assert all(
                utf16(m.text) <= (CAPTION_LIMIT if m.photo else MESSAGE_LIMIT)
                for m in h.session.messages(member.telegram_id)
            )
        home = anna.screen()
        await anna.tap_data(home, AskCb(plant_id=fern).pack())
        h.ai.available()
        await anna.send_text("Чому жовтіє листя?")
        h.ai.unavailable()
        assert "Reply in Ukrainian." in json.dumps(
            requests_of(h, "chat")[-1].body, ensure_ascii=False
        )

        # the four images, in Ukrainian: each has its own cache key and its own pixels
        render = h.container.get(Render)
        room, monstera_id = RoomId(h.ids["living_room"]), PlantId(monstera)
        makers: list[Callable[[Language], Awaitable[RenderResult]]] = [
            lambda lang: render.plant_card(monstera_id, lang=lang),
            lambda lang: render.room_map(room, lang=lang),
            lambda lang: render.sun_chart(monstera_id, lang=lang),
            lambda lang: render.health_timeline(monstera_id, lang=lang),
        ]
        for make in makers:
            ours, english = await make(Language.uk), await make(Language.en)
            assert ours.key != english.key and ours.path.read_bytes() != english.path.read_bytes()
        assert {kind for kind, lang, _ in drawn if lang is Language.uk} == set(RenderKind)
        words = [t.text for _, lang, spec in drawn if lang is Language.uk for t in spec.texts]
        assert words and latin_offenders(words) == {}, latin_offenders(words)

        # the admin's card of the plant shows the upgrade suggestion (a helper never sees it)
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Рослини")
        await alex.tap(alex.screen(), "Pelargonium")
        for _ in range(10):  # the first open of a plant asks its missing facts
            if not any(b.text == "Не зараз" for b in alex.buttons(alex.screen())):
                break
            await alex.tap(alex.screen(), "Не зараз")
        assert shown(suggestion.text) in shown(alex.screen().text), alex.screen().text

        # the check of the basil asks its question in Ukrainian, with the gnat note
        await alex.send_text("/home")
        await alex.tap(alex.screen(), "Рослини")
        await alex.tap(alex.screen(), "Basil")
        for _ in range(10):
            if not any(b.text == "Не зараз" for b in alex.buttons(alex.screen())):
                break
            await alex.tap(alex.screen(), "Не зараз")
        await alex.tap(alex.screen(), "Перевірити ґрунт")
        assert shown(wording_note) in shown(alex.screen().text), alex.screen().text

        # the plan of the calathea in recovery, as its critical diagnosis card offers it (🛟 button)
        await alex.send_text("/home")
        await alex.tap_data(alex.screen(), RescueCb(plant_id=pid(h, "calathea")).pack())

        # everything they were ever sent: the states above did reach her, in Ukrainian, and nothing is English
        texts = [*sent_to(h, anna), *sent_to(h, alex)]
        seen = "\n".join(shown(t) for t in texts)
        uk = Language.uk
        guarded = await engine.guarded_advice(sansevieria, lang=uk)
        wanted = {
            "hold": guarded.holds[0].reason,
            "alert": (await engine.guarded_advice(pelargonium, lang=uk)).alerts[0].summary,
            "risk": (await advisor.open_risks(lang=uk))[0].explanation,
            "pest protocol": (await advisor.active_pest_protocol(fern, lang=uk)).text,
            "pattern": (await advisor.room_patterns(lang=uk))[0].text,
            "report": (await advisor.latest_report(lang=uk)).headline,
            "plan": (await advisor.current_plan(pid(h, "calathea"), lang=uk)).steps[0].wording,
        }
        for name, text in wanted.items():
            assert text and shown(text) in seen, (name, text)
        for name, text in {
            "cadence question": "Удвічі рідше",
            "report notice": "Місячний звіт",
            "claim": "цим займається",
            "snooze": "відкладено на",
            "weather notice": "(прогноз)",
        }.items():
            assert text in seen, name
        assert latin_offenders(texts) == {}, sorted(latin_offenders(texts))
