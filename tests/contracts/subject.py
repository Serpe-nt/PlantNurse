"""The subject a conformance suite runs against."""

from dataclasses import dataclass
from typing import Any

from plantnurse.clock import ManualClock


@dataclass(frozen=True)
class Subject[T]:
    impl: T  # the implementation under test
    clock: ManualClock  # the clock it uses
    arrange: Any  # creates prerequisites through the implementation's own protocols
