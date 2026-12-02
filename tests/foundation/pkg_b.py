"""A test package that touches the FSM storage while registering."""

from aiogram.fsm.storage.memory import MemoryStorage

from plantnurse.container import Container

CALLS: list[str] = []
STORAGE = MemoryStorage()


def register(container: Container) -> None:
    CALLS.append("b")
    container.set_fsm_storage(STORAGE)
