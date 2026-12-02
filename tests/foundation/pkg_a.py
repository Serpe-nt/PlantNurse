"""A test package: records that register ran."""

from plantnurse.container import Container

CALLS: list[str] = []


def register(container: Container) -> None:
    CALLS.append("a")
