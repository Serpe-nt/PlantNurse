"""The fifteen reading cases: every level of every check kind on a plant whose medium fits."""

from __future__ import annotations

from plantnurse.domain.enums import CheckKind, ReadingLevel, ReadingMeaning

_PLANT = {
    CheckKind.top_2cm: "monstera",
    CheckKind.finger_depth: "monstera",
    CheckKind.whole_pot: "monstera",
    CheckKind.bark_weight: "orchid",
    CheckKind.reservoir: "pothos_reservoir",
}
_R, _N, _V = ReadingMeaning.ready, ReadingMeaning.not_ready, ReadingMeaning.veto
_L = ReadingLevel

CHECK_LEVELS_UNDER_TEST = [
    (_PLANT[kind], kind, level, meaning)
    for kind, levels in (
        (CheckKind.top_2cm, ((_L.dry, _R), (_L.still_moist, _N), (_L.wet, _V))),
        (CheckKind.finger_depth, ((_L.dry, _R), (_L.moist, _N), (_L.wet, _V))),
        (CheckKind.whole_pot, ((_L.dry_through, _R), (_L.moist_below, _N), (_L.wet, _V))),
        (CheckKind.bark_weight, ((_L.light_silvery, _R), (_L.heavy_or_green, _N), (_L.wet, _V))),
        (CheckKind.reservoir, ((_L.empty, _R), (_L.low, _R), (_L.fine, _V))),
    )
    for level, meaning in levels
]
