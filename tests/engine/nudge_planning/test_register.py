"""register(container): providers, the jobs of engine.md section 5, the subscribers, tolerance."""

from __future__ import annotations

from plantnurse.container import Daily, EveryTick, SettingRef
from plantnurse.domain.nudges import AdminNotices, NudgeStore, UrgentAlerts
from tests.engine.nudge_planning.conftest import NudgeWorld


async def test_the_three_protocols_are_provided(nudge_world: NudgeWorld) -> None:
    c = nudge_world.w.container
    assert c.has(NudgeStore) and c.has(UrgentAlerts) and c.has(AdminNotices)


async def test_the_jobs_have_the_names_schedules_and_order_of_engine_md_section_5(
    nudge_world: NudgeWorld,
) -> None:
    jobs = {j.name: j for j in nudge_world.w.container.jobs.list()}
    expected = {
        "engine.plan": (Daily(SettingRef("evaluation_time")), ("engine.evaluate",)),
        "engine.evening_reminder": (Daily(SettingRef("evening_reminder_time")), ()),
        "engine.escalate": (Daily(SettingRef("care_round_time")), ("engine.plan",)),
        "engine.quiet_week": (Daily(SettingRef("care_round_time")), ("engine.plan",)),
    }
    for name, (schedule, after) in expected.items():
        assert (jobs[name].schedule, jobs[name].after) == (schedule, after)
    for name in ("engine.release", "engine.expire_claims"):
        assert isinstance(jobs[name].schedule, EveryTick) and jobs[name].wake is not None


async def test_every_event_of_the_consumed_list_has_a_subscriber(nudge_world: NudgeWorld) -> None:
    names = set(nudge_world.w.container.events.subscribers())
    consumed = {
        "evaluation_completed",
        "occurrence_created",
        "occurrence_redated",
        "occurrence_resolved",
        "occurrence_snoozed",
        "bulk_completed",
        "reading_recorded",
        "voided",
        "status_changed",
        "plant_archived",
        "settings_changed",
        "switches_changed",
        "claim_expired",
        "member_removed",
    }
    assert {f"engine.nudge_planning.{e}" for e in consumed} <= names
