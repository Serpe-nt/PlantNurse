"""The nudges in Ukrainian: every surface, the sweep, two readers, paging and its limits (i18n.md section 8)."""

from __future__ import annotations

import html
import re
from datetime import date, timedelta
from typing import Any, cast

from plantnurse.bot.nudges.copy import COPY
from plantnurse.bot.nudges.pages import rerender_nudge
from plantnurse.bot.nudges.render import make_ctx, said_word, weather_line
from plantnurse.bot.nudges.runtime import Nudges, PhotoResult
from plantnurse.bot.nudges.sheets import shown_texts, stale_changed
from plantnurse.bot.ui.text import MESSAGE_LIMIT, rendered_length
from plantnurse.domain.engine import Hold
from plantnurse.domain.enums import (
    CareKind,
    DecisionAction,
    Language,
    PestType,
    PlantStatus,
    Role,
    TaskKind,
    TaskOrigin,
    TaskResponse,
    WeatherCondition,
)
from plantnurse.domain.light_weather import WeatherSummary
from plantnurse.domain.nudges import (
    AdminNoticeContent,
    CadenceQuestion,
    ClaimQuestionContent,
    EveningReminderContent,
    GustPayload,
    HeatPayload,
    NoRecipientPayload,
    OverdueTroublePayload,
    PestsNearbyPayload,
    QuietWeekContent,
    SpendThresholdPayload,
    SystemProblemPayload,
    UrgentAlertContent,
)
from plantnurse.domain.services import AdviceChanged, CareInput, CompletionInput
from tests.bot.nudges.conftest import ADMIN, HELPER, Runner
from tests.bot.nudges.test_delivery import alert
from tests.bot.nudges.test_paging import long_items
from tests.contracts.nudges import frost

UK = Language.uk
REPORT = "Your monthly plant report is ready — open it from Home."
WEATHER = WeatherSummary(
    local_date=date(2026, 12, 1),
    condition=WeatherCondition.partly_cloudy,
    mean_daytime_cloud_cover=40.0,
    max_temperature_c=12.4,
    min_temperature_c=3.0,
    precipitation_mm=0.0,
    low_light_day=True,
    global_light_ratio=0.5,
    is_forecast=True,
)


async def to_ukrainian(runner: Runner, *keys: str) -> None:
    users = runner.world.services.users
    for key in keys:
        await users.set_language(runner.actor(key), UK)


def runtime(runner: Runner) -> Nudges:
    return cast(Nudges, cast(Any, runner.sink)._rt)


def bot_messages(runner: Runner, uid: int) -> list[Any]:
    return [m for m in runner.h.session.messages(uid) if m.from_bot]


def texts_of(runner: Runner, uid: int) -> list[str]:
    """Every text and button label of the member's current messages."""
    out: list[str] = []
    for m in bot_messages(runner, uid):
        out.append(m.text)
        out += [b.text for row in m.rows for b in row]
    return out


def message_texts(runner: Runner, uid: int, message_id: int) -> list[str]:
    m = next(m for m in bot_messages(runner, uid) if m.message_id == message_id)
    return [m.text, *[b.text for row in m.rows for b in row]]


async def open_on(runner: Runner, uid: int, message_id: int, name: str) -> None:
    """Open the sheet of a plant's item on one particular message."""
    m = next(m for m in bot_messages(runner, uid) if m.message_id == message_id)
    number = re.search(rf"(\d+)\. \S+ <b>{re.escape(name)}</b>", m.text)
    assert number, m.text
    await tap_on(runner, uid, message_id, f"{number.group(1)} ")


async def tap_on(runner: Runner, uid: int, message_id: int, label: str) -> None:
    """Tap a button of one particular message (not only the newest)."""
    m = next(m for m in bot_messages(runner, uid) if m.message_id == message_id)
    button = next(b for row in m.rows for b in row if label in b.text)
    assert button.callback_data is not None
    await runner.tap_data(uid, message_id, button.callback_data)


def screen_texts(runner: Runner, uid: int) -> list[str]:
    return [runner.text(uid), *runner.labels(uid)]


MARKED = re.compile(
    r"\[uk\] .*$", re.M
)  # a text a fake marked: the rest of its line is the fake's English
TAG = re.compile(r"</?[A-Za-z][^>]*>")
LATIN = re.compile(r"[A-Za-z][A-Za-z0-9_'-]*")
ALLOWED = {
    "OK",
    "C",
}  # "°C" is a unit; names and the codes a payload carries are added per household


async def names_of(runner: Runner) -> set[str]:
    world = runner.world.services
    found = {p.nickname for p in await world.inventory.plants()}
    found |= {r.name for r in await world.inventory.rooms()}
    found |= {(await world.users.member(runner.member(k))).display_name for k in ("alex", "anna")}
    return {w.lower() for name in found for w in LATIN.findall(name)}


def latin_words(text: str, names: set[str]) -> list[str]:
    plain = html.unescape(TAG.sub("", MARKED.sub("", text)))
    plain = re.sub(r"\bQ\d+\b", "", plain)  # the label that tells two questions' buttons apart
    return [w for w in LATIN.findall(plain) if w.lower() not in names and w not in ALLOWED]


async def swept(runner: Runner, *uids: int) -> None:
    names = await names_of(runner)
    bad: list[tuple[str, list[str]]] = []
    for uid in uids:
        for text in texts_of(runner, uid):
            if words := latin_words(text, names):
                bad.append((text, words))
    assert not bad, bad


# -- each reader in their own language ------------------------------------------------------------------


async def test_each_member_gets_the_care_message_reminder_and_alert_in_their_own_language(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    item = await runner.item("monstera")
    await runner.create(
        await runner.care_content([item], report_month="2026-11", report_line=REPORT),
        ["alex", "anna"],
    )
    await runner.create(
        EveningReminderContent(local_date=date(2026, 12, 1), rooms=runner.rooms([item])),
        ["alex", "anna"],
    )
    await alert(runner, ["alex", "anna"])
    await runner.release()
    english, ukrainian = "\n".join(texts_of(runner, ADMIN)), "\n".join(texts_of(runner, HELPER))
    for phrase in ("Plant round", "Evening reminder", "Frost warning", "Open app"):
        assert phrase in english and phrase not in ukrainian
    for phrase in (
        "Догляд за рослинами",
        "Вечірнє нагадування",
        "Попередження про заморозки",
        "Відкрити застосунок",
    ):
        assert phrase in ukrainian and phrase not in english
    assert REPORT in english and REPORT not in ukrainian  # the report line is drawn, never copied
    assert COPY.t(UK, "head.report") in ukrainian
    assert "[uk]" in ukrainian and "[uk]" not in english  # the reader's language reached the engine


async def test_a_tap_by_one_member_redraws_the_other_copy_in_the_other_language(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    items = [await runner.item("monstera"), await runner.item("fern")]
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    await runner.tap(HELPER, "2")
    await runner.tap(HELPER, "Полито")  # Anna, in Ukrainian
    assert "done by Anna" in runner.text(ADMIN)  # Alex's copy, in English
    assert "виконано (Anna," in runner.text(HELPER)
    await runner.tap(ADMIN, "1")
    await runner.tap(ADMIN, "Watered")  # Alex, in English
    assert "виконано (Alex," in runner.text(HELPER)
    assert "done by Alex" in runner.text(ADMIN)
    assert "виконано" not in runner.text(ADMIN) and "done by" not in runner.text(HELPER)


async def test_a_sheet_open_on_an_item_someone_else_handled_shows_the_notice_in_its_own_language(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    await runner.create(
        await runner.care_content([await runner.item("monstera")]), ["alex", "anna"]
    )
    await runner.release()
    await runner.open(HELPER, "Monstera")
    await runner.open(ADMIN, "Monstera")
    await runner.tap(ADMIN, "Watered")
    assert "Monstera: уже виконано (Alex)." in runner.text(HELPER)
    assert "Alex already handled" not in runner.text(HELPER)


# -- the pieces ----------------------------------------------------------------------------------------


def test_the_weather_line_the_stale_line_and_the_answers_in_ukrainian() -> None:
    assert (
        weather_line(WEATHER, UK) == "Мінлива хмарність, 12 °C, день зі слабким світлом (прогноз)"
    )
    assert weather_line(WEATHER) == "Partly cloudy, 12 °C, low-light day (forecast)"
    changed = stale_changed(AdviceChanged(current_action=DecisionAction.skip, evidence=()), UK)
    assert changed.text == "Порада змінилася: Поливати не треба."
    assert [said_word(UK, a) for a in ("keep", "half", "stop", None)] == [
        "залишено як є.",
        "удвічі рідше.",
        "припинено для цієї рослини.",
        "відповідь дано.",
    ]


def test_every_plural_of_the_nudges_has_the_forms_ukrainian_needs() -> None:
    for count in (1, 2, 5, 21):
        assert str(count) in COPY.n(UK, "btn.bulk", count)
    assert COPY.n(UK, "btn.bulk", 2).endswith("виконаними")
    assert COPY.n(UK, "btn.bulk", 1).endswith("виконаним")
    assert "поливів" in COPY.n(UK, "bulk.marked", 5) and "поливи" in COPY.n(UK, "bulk.marked", 22)
    assert COPY.n(UK, "quiet.next", 11, day="вт").count("рослин)") == 1
    assert COPY.n(UK, "walk.line", 3, room="Х").endswith("рослини (Х)")


# -- the sweep -------------------------------------------------------------------------------------------


async def test_ukrainian_sweep_of_every_surface_has_no_word_in_latin_letters(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "alex", "anna")
    tasks = runner.world.services.tasks
    water = await runner.item("fern")
    other = await runner.item("sansevieria")
    rotate = await runner.item("monstera", TaskKind.rotate)
    check = await runner.item("aloe", TaskKind.check)
    photo = await runner.item("orchid", TaskKind.photo_request)
    refill = await runner.item("tradescantia_water", TaskKind.refill)
    follow = await runner.item("basil", TaskKind.follow_up)
    walk = [
        await runner.item(p, TaskKind.check, origin=TaskOrigin.first_check)
        for p in ("calathea", "pothos_reservoir")
    ]
    await runner.open_claim(water)
    await tasks.snooze(runner.actor("alex", Role.admin), rotate.occurrence_id, date(2026, 12, 2))
    content = await runner.care_content(
        [water, other, rotate, check, photo, refill, follow],
        report_month="2026-11",
        report_line=REPORT,
        cadence_questions=(
            CadenceQuestion(plant_id=runner.plant("fern"), kind=TaskKind.rotate),
            CadenceQuestion(plant_id=runner.plant("aloe"), kind=TaskKind.mist),
        ),
    )
    content = content.model_copy(
        update={"soil_walks": (runner.walk("living_room", walk),), "weather": WEATHER}
    )
    nudge = await runner.create(content, ["alex", "anna"])
    await runner.release()
    seen: list[str] = []
    for uid in (ADMIN, HELPER):
        seen += screen_texts(runner, uid)
    # a done item with its undo, the bulk flow, a cadence answer
    first = bot_messages(runner, HELPER)[0].message_id
    await tap_on(runner, HELPER, first, "Залишити")
    await tap_on(runner, HELPER, first, "Позначити")
    seen += message_texts(runner, HELPER, first)
    await tap_on(runner, HELPER, first, "Так, позначити")
    seen += message_texts(runner, HELPER, first)
    await tap_on(runner, HELPER, first, "Скасувати все")
    seen += message_texts(runner, HELPER, first)
    # the sheets of the kinds
    for label in ("Monstera", "Aloe", "Basil"):
        await open_on(runner, HELPER, first, label)
        seen += screen_texts(runner, HELPER)
        await tap_on(runner, HELPER, first, "Назад до списку")
    await open_on(runner, HELPER, first, "Orchid")
    await tap_on(runner, HELPER, first, "Надіслати фото")
    seen += message_texts(runner, HELPER, first)
    translations = cast(Any, runner.h.ai).translations
    translations.stored[(UK, "Leaves are firmer.")] = "Листя стало міцнішим."
    translations.stored[(UK, "Retake in daylight.")] = "Зробіть нове фото при денному світлі."
    runtime(runner).mem.photos[(HELPER, photo.occurrence_id)] = PhotoResult(
        "inconclusive", "Leaves are firmer.", "Retake in daylight."
    )
    plant = await runner.world.services.inventory.plant(photo.plant_id)
    await tasks.complete(  # her own tap on the open sheet resolves it, and the sheet stays open on the result
        runner.actor("anna"),
        photo.occurrence_id,
        plant.care_state_revision,
        CompletionInput(response=TaskResponse.not_now),
        operation_id="sweep:photo",
    )
    await runner.emit()
    seen += message_texts(runner, HELPER, first)
    assert any("Листя стало міцнішим." in t for t in seen)
    assert nudge.id
    # alerts, the quiet note, the claim question and the admin notices
    now = runner.h.clock.now()
    base = {"plant_ids": (runner.plant("basil"),), "raised_at": now}
    for key, payload in (
        ("frost", frost(now)),
        ("heat", HeatPayload(max_temp_c=36.4, first_hour=now)),
        ("gust", GustPayload(max_gust_ms=17.6, first_hour=now)),
        (
            "overdue",
            OverdueTroublePayload(
                occurrence_id=follow.occurrence_id,
                task_kind=TaskKind.water,
                original_latest_on=date(2026, 11, 28),
                status=PlantStatus.critical,
            ),
        ),
        (
            "pests",
            PestsNearbyPayload(
                pest_type=PestType.fungus_gnats,
                source_plant_id=runner.plant("fern"),
                occurrence_id=None,
            ),
        ),
        (
            "pests_any",
            PestsNearbyPayload(
                pest_type=None, source_plant_id=runner.plant("fern"), occurrence_id=None
            ),
        ),
    ):
        await runner.create(
            UrgentAlertContent(key=f"{key}:sweep", payload=payload, **base),
            ["alex", "anna"],
            plant_id=runner.plant("basil"),
        )
    await runner.create(
        EveningReminderContent(local_date=date(2026, 12, 1), rooms=runner.rooms([water, other])),
        ["alex", "anna"],
    )
    await runner.create(
        QuietWeekContent(
            local_date=date(2026, 12, 1), next_care_day=date(2026, 12, 4), plant_count=3
        ),
        ["anna"],
    )
    await runner.create(
        QuietWeekContent(local_date=date(2026, 12, 1), next_care_day=None, plant_count=0), ["alex"]
    )
    expired = await runner.item("sansevieria", must_do=True)
    await runner.open_claim(expired)
    runner.h.clock.advance(timedelta(hours=2, minutes=1))
    await tasks.expire_claims(runner.h.clock.now())
    await runner.create(
        ClaimQuestionContent(
            occurrence_id=expired.occurrence_id,
            plant_id=expired.plant_id,
            member_id=runner.member("anna"),
            task_kind=TaskKind.water,
            claimed_at=runner.h.clock.now() - timedelta(hours=2),
            expired_at=runner.h.clock.now(),
        ),
        ["anna"],
    )
    for key, notice in (
        (
            "spend",
            SpendThresholdPayload(month="2026-11", threshold_usd="10.00", spend_usd="12.345"),
        ),
        (
            "nobody",
            NoRecipientPayload(
                occurrence_id=follow.occurrence_id,
                plant_id=follow.plant_id,
                task_kind=TaskKind.check,
                since=now,
            ),
        ),
        ("system", SystemProblemPayload(code="job_failed", subject="backup")),
    ):
        await runner.create(
            AdminNoticeContent(key=f"{key}:sweep", payload=notice, raised_at=now), ["alex"]
        )
    await runner.release()
    for uid in (ADMIN, HELPER):
        seen += texts_of(runner, uid)
    names = await names_of(runner) | {"job_failed", "backup", "q1", "q2"}
    bad = [(t, w) for t in seen if (w := latin_words(t, names))]
    assert not bad, bad
    assert any("Попередження про спеку" in t for t in seen) and any(
        "Нікому повідомити" in t for t in seen
    )
    assert any("12,35" in t or "12,34" in t for t in seen)  # a decimal comma


# -- paging and the limits in Ukrainian --------------------------------------------------------------------

LONG = 30


def pages_of(runner: Runner, uid: int) -> list[Any]:
    return bot_messages(runner, uid)


async def test_ukrainian_pages_split_within_the_limit_and_fit_after_done_by_and_claim_lines(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "alex", "anna")
    items = await long_items(runner, LONG)
    await runner.create(await runner.care_content(items), ["alex", "anna"])
    await runner.release()
    assert len(pages_of(runner, HELPER)) > 1
    tasks = runner.world.services.tasks
    admin = runner.actor("alex", Role.admin)
    for i, item in enumerate(items):
        if i % 2 == 0:
            await tasks.claim(runner.actor("anna"), item.occurrence_id)
        else:
            await runner.world.services.care.log_care(
                admin, item.plant_id, CareInput(kind=CareKind.water)
            )
    await runner.emit()
    for uid in (ADMIN, HELPER):
        text = "".join(m.text for m in pages_of(runner, uid))
        assert text.count("виконано (") == LONG // 2
        assert text.count("цим займається") == LONG // 2
        for message in pages_of(runner, uid):
            assert rendered_length(message.text) <= MESSAGE_LIMIT


async def test_model_written_texts_with_no_translation_yet_still_fit_when_the_longest_one_arrives(
    runner: Runner,
) -> None:
    """i18n.md 5.10: a text with no translation counts as the most a translation may be (1.5 times plus 40)."""
    await to_ukrainian(runner, "anna")
    arrived = {"yes": False}
    engine = runner.world.engine
    real = engine.guarded_advice

    async def advice(plant_id: Any, lang: Language = Language.en) -> Any:
        found = await real(plant_id)
        technique = (
            "Soak the pot for ten minutes, let it drain well, then empty the saucer. " * 10
        )[:660]
        reason = (
            "The soil is still wet from the last watering, so waiting a few days is best. " * 10
        )[:660]
        if lang is UK and arrived["yes"]:  # the longest translation the checks allow
            technique, reason = ("ж" * (len(t) * 3 // 2 + 40) for t in (technique, reason))
        hold = Hold(kind="water", reason=reason, evidence=())
        return found.model_copy(update={"technique": technique, "holds": (hold,)})

    engine.guarded_advice = advice
    items = await long_items(runner, 12)
    nudge = await runner.create(await runner.care_content(items), ["anna"])
    await runner.release()
    assert len(pages_of(runner, HELPER)) > 1
    arrived["yes"] = True
    await runner.pumped(rerender_nudge(runtime(runner), nudge.id))
    assert any("жжжж" in m.text for m in pages_of(runner, HELPER))
    for message in pages_of(runner, HELPER):
        assert rendered_length(message.text) <= MESSAGE_LIMIT
        numbered = [ln for ln in message.text.splitlines() if re.match(r"\d+\. ", ln)]
        assert numbered and all(
            "<b>" in ln for ln in numbered
        )  # no page fell back to the compact form


async def test_stored_comparison_texts_are_translated_for_a_ukrainian_reader_only(
    runner: Runner,
) -> None:
    await to_ukrainian(runner, "anna")
    translations = cast(Any, runner.h.ai).translations
    translations.stored[(UK, "Leaves are firmer.")] = "Листя стало міцнішим."
    english = await make_ctx(runtime(runner), runner.actor("alex", Role.admin))
    ukrainian = await make_ctx(runtime(runner), runner.actor("anna"))
    assert await shown_texts(english, "Leaves are firmer.", None) == ("Leaves are firmer.", "")
    assert translations.queued == []  # an English reader never touches the cache
    assert await shown_texts(ukrainian, "Leaves are firmer.", None, "Retake it.") == (
        "Листя стало міцнішим.",
        "",
        "Retake it.",  # no translation yet: English, and queued for the next time
    )
    assert translations.queued == [(UK, "Retake it.")]
