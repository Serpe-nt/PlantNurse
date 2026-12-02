"""package_state: a small JSON store, one namespace per package (app.md section 1).

The documented workaround when a package needs a column that does not exist yet.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from typing import Any, Protocol

from sqlalchemy import Integer, Text, cast, delete, func, select
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncSession

from plantnurse.clock import Clock
from plantnurse.db.models.core import PackageStateRow

type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None

MAX_VALUE_BYTES = 64 * 1024  # a value over 64 KB is refused


def canonical_dumps(value: object) -> str:
    """Canonical JSON text: keys sorted at every depth, no whitespace, shortest float form."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(int(value))
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("NaN and infinity are not JSON")
        return "0.0" if value == 0 else repr(value)  # -0.0 is written 0.0
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list | tuple):
        return "[" + ",".join(canonical_dumps(v) for v in value) + "]"
    if isinstance(value, Mapping):
        if not all(isinstance(k, str) for k in value):
            raise TypeError("JSON object keys must be strings")
        items = sorted(value.items())
        return (
            "{"
            + ",".join(
                f"{json.dumps(k, ensure_ascii=False)}:{canonical_dumps(v)}" for k, v in items
            )
            + "}"
        )
    raise TypeError(f"not a JSON value: {type(value).__name__}")


def cast_rowcount(result: Any) -> int:
    return int(result.rowcount)


class SessionSource(Protocol):
    def session(self) -> AbstractAsyncContextManager[AsyncSession]: ...


class StateHandle:
    """Reads and writes only its own package's keys. Created once per package by the container."""

    def __init__(self, package: str, db: SessionSource, clock: Clock) -> None:
        if not package:
            raise ValueError("package name is empty")
        self.package = package
        self._db = db
        self._clock = clock

    def _row(self, key: str, text: str) -> dict[str, object]:
        return {
            "package": self.package,
            "key": key,
            "value": text,
            "updated_at": self._clock.now(),
        }

    @staticmethod
    def _encode(value: JsonValue) -> str:
        text = canonical_dumps(value)
        if len(text.encode("utf-8")) > MAX_VALUE_BYTES:
            raise ValueError("value is over 64 KB")
        return text

    async def get(self, session: AsyncSession, key: str) -> JsonValue | None:
        stmt = select(PackageStateRow.value).where(
            PackageStateRow.package == self.package, PackageStateRow.key == key
        )
        text = (await session.execute(stmt)).scalar_one_or_none()
        return None if text is None else json.loads(text)

    async def set(self, session: AsyncSession, key: str, value: JsonValue) -> None:
        stmt = insert(PackageStateRow).values(self._row(key, self._encode(value)))
        stmt = stmt.on_conflict_do_update(
            index_elements=["package", "key"],
            set_={"value": stmt.excluded.value, "updated_at": stmt.excluded.updated_at},
        )
        await session.execute(stmt)

    async def delete(self, session: AsyncSession, key: str) -> None:
        await session.execute(
            delete(PackageStateRow).where(
                PackageStateRow.package == self.package, PackageStateRow.key == key
            )
        )

    async def increment(self, session: AsyncSession, key: str, by: int = 1) -> int:
        """Atomic add; a missing key counts as 0. Meant for counter keys only."""
        upsert = insert(PackageStateRow).values(self._row(key, str(by)))
        stmt = upsert.on_conflict_do_update(
            index_elements=["package", "key"],
            set_={
                "value": cast(cast(PackageStateRow.value, Integer) + by, Text),
                "updated_at": upsert.excluded.updated_at,
            },
        ).returning(PackageStateRow.value)
        return int((await session.execute(stmt)).scalar_one())

    async def set_if_absent(self, session: AsyncSession, key: str, value: JsonValue) -> bool:
        stmt = insert(PackageStateRow).values(self._row(key, self._encode(value)))
        result = await session.execute(
            stmt.on_conflict_do_nothing(index_elements=["package", "key"])
        )
        return bool(cast_rowcount(result) == 1)

    async def list(self, prefix: str = "") -> Mapping[str, JsonValue]:
        stmt = (
            select(PackageStateRow.key, PackageStateRow.value)
            .where(
                PackageStateRow.package == self.package,
                func.substr(PackageStateRow.key, 1, len(prefix)) == prefix,
            )
            .order_by(PackageStateRow.key)
        )
        async with self._db.session() as session:
            rows = (await session.execute(stmt)).all()
        return {key: json.loads(text) for key, text in rows}
