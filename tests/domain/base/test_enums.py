"""Enums: values match domain.md section 2, ordering, nudge switches, config keys."""

from __future__ import annotations

import re
from enum import IntEnum, StrEnum
from pathlib import Path

import pytest

from plantnurse import container
from plantnurse.config import DEFAULTS
from plantnurse.domain import enums
from plantnurse.domain.enums import (
    CHORE_KINDS,
    NUDGE_SWITCH,
    ActorKind,
    CareOrigin,
    LightClass,
    NudgeKind,
    NudgeSwitch,
    PhotoSize,
    PlantStatus,
    RouterStage,
    TaskKind,
    ToxicityLevel,
    Wall,
    WateringSensitivity,
)

CONTRACT = Path(__file__).parents[3] / "docs" / "contracts" / "domain.md"


def contract_enums() -> dict[str, list[str]]:
    """Member names per enum from the section 2 table of domain.md."""
    section = CONTRACT.read_text().split("## 2. Enums")[1].split("`NUDGE_SWITCH")[0]
    found: dict[str, list[str]] = {}
    for line in section.splitlines():
        match = re.match(r"\| `(\w+)`( \(IntEnum\))? \| (.*) \|$", line)
        if match:
            cell = re.sub(r"\([^)]*\)", "", match.group(3))  # drop the explanations
            found[match.group(1)] = re.findall(r"`(\w+)`", cell)
    return found


CONTRACT_ENUMS = contract_enums()


def test_the_contract_table_was_parsed() -> None:
    assert len(CONTRACT_ENUMS) > 100
    assert CONTRACT_ENUMS["Role"] == ["admin", "helper"]


@pytest.mark.parametrize("name", sorted(CONTRACT_ENUMS))
def test_enum_has_the_contract_members(name: str) -> None:
    enum = getattr(enums, name)
    assert [member.name for member in enum] == CONTRACT_ENUMS[name]


@pytest.mark.parametrize("name", sorted(CONTRACT_ENUMS))
def test_enum_kind_and_values(name: str) -> None:
    enum = getattr(enums, name)
    if name == "RouterStage":
        assert issubclass(enum, IntEnum)
        return
    assert issubclass(enum, StrEnum)
    if name not in {"Wall", "PhotoSize"}:
        assert all(member.value == member.name for member in enum)


def test_values_that_differ_from_their_names() -> None:
    assert [w.value for w in Wall] == ["A", "B", "C", "D"]
    assert PhotoSize.px2576.value == "2576"
    assert PhotoSize.px1568.value == "1568"
    assert [int(s) for s in RouterStage] == [1, 2, 3, 4, 5, 6]


def test_job_outcome_is_the_foundations() -> None:
    assert enums.JobOutcome is container.JobOutcome


def test_brief_values_are_present() -> None:
    assert {k.value for k in ActorKind} == {"admin", "helper", "none", "system"}
    assert {"water", "check", "rotate", "clean_leaves", "feed", "mist", "pest_check"} <= {
        k.value for k in TaskKind
    }
    assert CareOrigin.intake.value == "intake"


def test_severity_ordering() -> None:
    assert PlantStatus.healthy < PlantStatus.stressed < PlantStatus.critical
    assert max(PlantStatus) is PlantStatus.critical
    assert ToxicityLevel.non_toxic < ToxicityLevel.mild < ToxicityLevel.toxic
    assert sorted([PlantStatus.critical, PlantStatus.healthy]) == [
        PlantStatus.healthy,
        PlantStatus.critical,
    ]
    assert not PlantStatus.stressed < PlantStatus.stressed
    assert PlantStatus.stressed <= PlantStatus.stressed


def test_every_nudge_kind_maps_to_a_switch() -> None:
    assert set(NUDGE_SWITCH) == set(NudgeKind)
    assert NUDGE_SWITCH[NudgeKind.urgent_alert] is NudgeSwitch.urgent_alerts
    assert NUDGE_SWITCH[NudgeKind.admin_notice] is NudgeSwitch.always_on
    care = {k for k, s in NUDGE_SWITCH.items() if s is NudgeSwitch.care_messages}
    assert care == {
        NudgeKind.care_message,
        NudgeKind.evening_reminder,
        NudgeKind.quiet_week_note,
        NudgeKind.claim_question,
    }


def test_chore_kinds() -> None:
    assert {k.value for k in CHORE_KINDS} == {
        "rotate", "clean_leaves", "feed", "mist", "humidity_care", "pest_check", "repot_check",
    }  # fmt: skip


def test_config_defaults_are_keyed_by_enum_values() -> None:
    assert set(DEFAULTS.snooze_allowance_days) == {s.value for s in WateringSensitivity}
    assert set(DEFAULTS.light_class_thresholds) == {c.value for c in LightClass}
    assert set(DEFAULTS.chore_windows_days) <= {k.value for k in TaskKind}
