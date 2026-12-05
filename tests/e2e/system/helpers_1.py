"""Helpers of the system scenarios A, E, F, G, H and L (T53a1), built on tests/e2e/harness.py."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
from typing import Any

from sqlalchemy import func, select, text

from plantnurse.db.models import Base
from plantnurse.db.models.core import PackageStateRow
from tests.e2e.harness import Harness, Member
from tests.fakes.claude_client import RecordedRequest

STRANGER_ID = 555001


async def table_counts(h: Harness) -> dict[str, int]:
    """Row count of every table of the real database (the schema's metadata, nothing assumed)."""
    out: dict[str, int] = {}
    async with h.container.db.session() as session:
        for table in Base.metadata.sorted_tables:
            out[table.name] = int(
                (await session.execute(select(func.count()).select_from(table))).scalar_one()
            )
    return out


async def raw_rows(h: Harness, sql: str) -> list[Any]:
    async with h.container.db.session() as session:
        return list((await session.execute(text(sql))).all())


def stranger(h: Harness, telegram_id: int = STRANGER_ID, name: str = "Eve") -> Member:
    return Member(h, name.lower(), telegram_id, name)


def requests_of(h: Harness, route: str) -> list[RecordedRequest]:
    return [r for r in h.claude.requests if r.route == route]


def traffic_hash(h: Harness) -> str:
    """A hash of every recorded Telegram call (method, chat, text): equal across identical runs."""
    dump = json.dumps(h.traffic())
    dump = re.sub(r"inv_[A-Za-z0-9_-]+", "inv_CODE", dump)  # an invite code is random on purpose
    return hashlib.sha256(dump.encode()).hexdigest()


def report_traffic(h: Harness) -> None:
    """Print one line per test, "TRAFFIC <test> <hash>", for comparing identical runs."""
    test = os.environ.get("PYTEST_CURRENT_TEST", "?").split("::")[-1].split(" ")[0]
    print(f"\nTRAFFIC {test} {traffic_hash(h)}")


# --- chat request invariants (ai-routes.md 3.1 and Chat rules 3-5) -----------------------------------------

DATA_FENCE = re.compile(r"<data\b[^>]*>.*?</data>", re.DOTALL)
VOLATILE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}\b")  # an ISO date or a clock time


def blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message["content"]
    return [{"type": "text", "text": content}] if isinstance(content, str) else list(content)


def assert_no_volatile(part: str, text: str) -> None:
    found = VOLATILE.search(DATA_FENCE.sub(" ", text))
    assert found is None, f"{part} carries a date or a time: {found and found.group(0)!r}"


def assert_chat_session(requests: list[RecordedRequest]) -> None:
    """The invariants over the chat requests of ONE session, in order. Raises AssertionError on a break."""
    assert requests, "no chat request to check"
    first = requests[0].body
    system = [b["text"] for b in first["system"]]
    dossier = blocks(first["messages"][0])[0]["text"]
    for part, body_text in (("A", system[0]), ("R", system[1]), ("B", dossier)):
        assert_no_volatile(part, body_text)
    previous: list[dict[str, Any]] = []
    for n, request in enumerate(requests, start=1):
        body = request.body
        assert [b["text"] for b in body["system"]] == system, f"turn {n}: the system block moved"
        messages = body["messages"]
        assert messages[0]["role"] == "user"
        assert blocks(messages[0])[0]["text"] == dossier, f"turn {n}: the dossier text moved"
        assert messages[1]["role"] == "system" and messages[1]["content"].startswith("Today:"), (
            f"turn {n}: today's facts are not the system message after the first user message"
        )
        assert "Guarded advice" in messages[1]["content"]
        for i, message in enumerate(messages):
            if message["role"] == "system":
                assert i > 0 and messages[i - 1]["role"] == "user", (
                    f"turn {n}: system message misplaced"
                )
            if message["role"] == "assistant":
                kinds = {b["type"] for b in blocks(message)}
                assert kinds == {"text"}, f"turn {n}: a replayed answer carries {kinds}"
        assert messages[-1]["role"] in ("user", "system")
        assert previous == messages[: len(previous)], f"turn {n}: an earlier message was rewritten"
        previous = copy.deepcopy(messages)
        # A change note is last, after the newest user message, never before it.
        user_at = max(i for i, m in enumerate(messages) if m["role"] == "user")
        assert all(m["role"] == "system" for m in messages[user_at + 1 :])


def with_changed_dossier(requests: list[RecordedRequest], text: str) -> list[RecordedRequest]:
    """A copy of the requests with the dossier of every one of them ending in text."""
    out = copy.deepcopy(requests)
    for request in out:
        first = blocks(request.body["messages"][0])
        first[0]["text"] += text
        request.body["messages"][0]["content"] = first
    return out


async def state_value(h: Harness, package: str, key: str) -> Any:
    """One package_state value (read-only, whichever package owns it)."""
    rows = await h.query(
        select(PackageStateRow).where(
            PackageStateRow.package == package, PackageStateRow.key == key
        )
    )
    if not rows:
        return None
    value = rows[0].value
    return json.loads(value) if isinstance(value, str) else value


async def active_plant_of(h: Harness, member_key: str) -> int | None:
    """The plant the member is talking about (the bot's package state), or None."""
    value = await state_value(h, "bot", f"active_plant:{h.ids[member_key]}")
    return int(value["plant_id"]) if value else None
