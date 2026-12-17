from __future__ import annotations

import io
import json
import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from aiogram.types import CallbackQuery, Chat, Message, Update, User
from sqlalchemy import text

from plantnurse.config import Settings
from plantnurse.container import Database
from plantnurse.logging import configure_logging, update_fields

from .conftest import BOT_TOKEN, META_KEY

HASH = "a1" * 32


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    out = io.StringIO()
    yield out
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def lines(stream: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_library_loggers_come_out_as_one_json_line_through_the_root_handler(
    settings: Settings, stream: io.StringIO
) -> None:
    configure_logging(settings, stream)
    for name in ("uvicorn.error", "aiogram.event", "sqlalchemy.engine"):
        logging.getLogger(name).warning("hello from %s", name)
    got = lines(stream)
    assert [entry["logger"] for entry in got] == [
        "uvicorn.error",
        "aiogram.event",
        "sqlalchemy.engine",
    ]
    for entry in got:
        assert {"ts", "level", "logger", "message"} <= entry.keys()
        assert str(entry["ts"]).endswith("Z")
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "aiogram", "sqlalchemy"):
        assert logging.getLogger(name).handlers == []
        assert logging.getLogger(name).propagate


def test_secrets_are_redacted(settings: Settings, stream: io.StringIO) -> None:
    configure_logging(settings, stream)
    log = logging.getLogger("uvicorn.error")
    secrets = [
        "123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw",
        "sk-ant-api03-abcDEF123_xyz",
        META_KEY,
        BOT_TOKEN,
        f"hash={HASH}",
        f"Authorization: tma query_id=AAH&user=%7B%7D&hash={HASH}",
    ]
    for secret in secrets:
        log.error("value %s end", secret)
    log.error("fields", extra={"detail": {"token": BOT_TOKEN}})
    output = stream.getvalue()
    for secret in (*secrets[:5], "query_id=AAH", HASH):
        assert secret not in output
    assert output.count("[REDACTED]") >= 7
    assert "Authorization: tma [REDACTED]" in output


def test_a_token_inside_a_bot_api_url_is_redacted(settings: Settings, stream: io.StringIO) -> None:
    configure_logging(settings, stream)
    foreign = "987654321:AAEhBP0av28bXdIEjyTB4kuhMv5gaWvBWfI"  # not the configured token
    logging.getLogger("aiohttp").error("GET https://api.telegram.org/bot%s/getMe", foreign)
    assert foreign not in stream.getvalue()
    assert "/bot[REDACTED]/getMe" in stream.getvalue()


@pytest.mark.parametrize("level", ["DEBUG", "INFO", "WARNING"])
def test_aiogram_debug_records_never_reach_the_log(
    make_settings: Callable[..., Settings], stream: io.StringIO, level: str
) -> None:
    configure_logging(make_settings(log_level=level), stream)
    event = logging.getLogger("aiogram.event")
    event.debug("Unknown update type: %r", "Update(text='my private plant note')")
    event.info("Update id=1 is handled")
    event.warning("kept")
    output = stream.getvalue()
    assert "private plant note" not in output
    assert ("Update id=1 is handled" in output) == (level != "WARNING")
    assert "kept" in output


def test_access_log_has_no_query_string(settings: Settings, stream: io.StringIO) -> None:
    configure_logging(settings, stream)
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET", "/api/x?tgWebAppData=abc", "1.1", 200
    )
    assert "tgWebAppData" not in stream.getvalue()
    assert "/api/x" in stream.getvalue()


def test_exception_messages_stay_out_of_the_log(settings: Settings, stream: io.StringIO) -> None:
    configure_logging(settings, stream)
    try:
        raise ValueError("my fern looks sad")
    except ValueError:
        logging.getLogger("x").exception("failed")
    output = stream.getvalue()
    assert "my fern looks sad" not in output
    assert json.loads(output)["exc_type"] == "ValueError"


def _message(text_: str) -> Message:
    return Message.model_validate(
        {
            "message_id": 11,
            "date": 1_700_000_000,
            "chat": {"id": 42, "type": "private"},
            "from": {"id": 7, "is_bot": False, "first_name": "A"},
            "text": text_,
        }
    )


def test_update_fields_has_identifiers_only() -> None:
    update = Update(update_id=99, message=_message("my fern looks sad"))
    fields = update_fields(update)
    assert fields == {
        "update_id": 99,
        "update_type": "message",
        "user_id": 7,
        "chat_id": 42,
        "message_id": 11,
    }
    assert "fern" not in json.dumps(fields)


def test_update_fields_for_a_callback_query() -> None:
    query = CallbackQuery(
        id="1",
        from_user=User(id=7, is_bot=False, first_name="A"),
        chat_instance="c",
        data="secret-callback",
        message=_message("hi"),
    )
    fields = update_fields(Update(update_id=5, callback_query=query))
    assert fields["update_type"] == "callback_query"
    assert (fields["user_id"], fields["chat_id"], fields["message_id"]) == (7, 42, 11)
    assert "secret-callback" not in json.dumps(fields)
    assert update_fields(Update(update_id=6))["update_type"] == "unknown"
    assert Chat(id=1, type="private").id == 1


@pytest.mark.parametrize("level", ["DEBUG", "INFO"])
async def test_http_clients_never_log_urls_or_bodies(
    make_settings: Callable[..., Settings], stream: io.StringIO, level: str
) -> None:
    import anthropic
    import httpx
    import httpx2

    configure_logging(make_settings(log_level=level), stream)
    for name in ("httpx", "httpx2", "httpcore", "anthropic", "aiohttp"):
        assert logging.getLogger(name).getEffectiveLevel() == logging.WARNING
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    ) as client:
        await client.get("https://api.open-meteo.com/v1/search", params={"name": "Kreuzberg-city"})
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda r: httpx2.Response(200, json={}))
    ) as client2:
        await client2.post("https://example.test/v1/x?name=Kreuzberg-city", json={"t": "FERNTEXT"})
    sdk = anthropic.AsyncAnthropic(
        api_key="sk-ant-api03-dummy",
        max_retries=0,
        http_client=httpx2.AsyncClient(
            transport=httpx2.MockTransport(lambda r: httpx2.Response(500, json={}))
        ),
    )
    with pytest.raises(anthropic.APIStatusError):
        await sdk.messages.create(
            model="claude-sonnet-5-5",
            max_tokens=5,
            messages=[{"role": "user", "content": "FERNTEXT"}],
        )
    for name in ("httpx", "httpx2", "httpcore", "anthropic", "anthropic._base_client", "aiohttp"):
        logging.getLogger(name).info("GET https://x.test/?name=Kreuzberg-city FERNTEXT")
        logging.getLogger(name).debug("GET https://x.test/?name=Kreuzberg-city FERNTEXT")
    output = stream.getvalue()
    assert "Kreuzberg-city" not in output and "FERNTEXT" not in output


async def test_sql_parameters_never_reach_the_log_even_at_debug(
    make_settings: Callable[..., Settings], stream: io.StringIO, tmp_path: Path
) -> None:
    settings = make_settings(log_level="DEBUG", data_dir=tmp_path / "d")
    settings.data_dir.mkdir()
    configure_logging(settings, stream)
    db = Database(settings)
    try:
        async with db.transaction() as session:
            await session.execute(text("CREATE TABLE t (v text)"))
            await session.execute(text("INSERT INTO t VALUES (:v)"), {"v": "secret-note-text"})
        with pytest.raises(Exception):  # noqa: B017
            async with db.session() as session:
                await session.execute(
                    text("SELECT nope FROM t WHERE v = :v"), {"v": "secret-note-text"}
                )
    finally:
        await db.close()
    assert "secret-note-text" not in stream.getvalue()
