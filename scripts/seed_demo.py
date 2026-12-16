"""Seed a demo household: the canonical one from tests/fakes/household.py plus two weeks of history.

    python scripts/seed_demo.py [--force]        (from the repository root)

This is a dev/demo tool. It imports the canonical household from the repository's tests/ folder,
so it needs the source checkout and does not run inside the production image.

Everything goes through the real services and protocols (no SQL). History is written in time order
with a manual clock that starts 14 days ago and ends at the real now, so every entry carries
both times: when it happened and, a little later, when it was recorded.

A second run changes nothing (the demo marker in package_state). A seed that dies midway on a database
it created leaves a "seeding" marker; the next run deletes that database file and starts over. A database that holds plants and
no marker, and ENV=production, are refused unless --force is given. The canonical household makes
Telegram ID 100001 the admin and 100002 a helper, so ADMIN_USER_ID must be 100001: the script
refuses anything else even with --force, because it would demote the real admin.

Every guard runs before anything is written: an existing database is first looked at without
migrating it (migration status, then the plants and the marker through the services), so a refusal
leaves the file as it was. A database that is not at the current migration is refused: start the
app once to migrate it.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

# Run as a script, only scripts/ is on sys.path; the repository root holds tests/.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw
from tests.fakes.claude_client import FakeClaudeClient
from tests.fakes.household import (
    ADMIN_TELEGRAM_ID,
    CANONICAL_HOUSEHOLD,
    HELPER_TELEGRAM_ID,
    load_household,
    seed_cycles,
)

from plantnurse.app import build_app
from plantnurse.clock import ManualClock, SystemClock
from plantnurse.config import Settings, SettingsError
from plantnurse.container import Container
from plantnurse.db.migrate import migration_status
from plantnurse.domain.actor import SYSTEM, Actor, member_actor
from plantnurse.domain.enums import (
    DiagnosisAction,
    IssueKey,
    LastWateringBand,
    ObservationKind,
    PestType,
    PhotoSource,
    StandingRiskKind,
    ViewType,
)
from plantnurse.domain.errors import Refused
from plantnurse.domain.ids import PlantId
from plantnurse.domain.services import (
    Care,
    DiagnosisActionItem,
    DiagnosisCause,
    DiagnosisContent,
    FollowUpSpec,
    Health,
    Household,
    Inventory,
    MessageMap,
    Notes,
    Photos,
    ServicesBundle,
    Tasks,
    Users,
)

PACKAGE = "seed_demo"  # the package_state namespace of the marker
MARKER_KEY = "demo"
HISTORY_DAYS = 14  # how far back the history starts
PACKAGES = [  # the engine reads species through the AI package; no bot, web, art or weather
    "plantnurse.services",
    "plantnurse.engine",
    "plantnurse.care",
    "plantnurse.ai",
]

# plant key: (completed cycles, days between waterings, days ago the last one was, who). Each plant
# starts at most 13 days ago. "alex" is the admin, "anna" the helper.
HISTORY: dict[str, tuple[int, int, int, str]] = {
    "monstera": (2, 6, 1, "alex"),
    "sansevieria": (1, 12, 1, "anna"),
    "orchid": (2, 6, 1, "alex"),
    "pothos_reservoir": (2, 6, 1, "anna"),
    "calathea": (3, 4, 1, "alex"),
    "fern": (3, 4, 1, "anna"),
    "aloe": (1, 12, 1, "alex"),
    "tradescantia_water": (2, 6, 1, "anna"),
    "basil": (3, 4, 1, "alex"),
    "rosemary": (1, 12, 1, "anna"),
    "pelargonium": (2, 6, 1, "alex"),
}
INTAKE_PLANT = "unknown_plant"  # a watering the owner reported at intake, not one anybody logged
DIAGNOSED_PLANT = "fern"  # one diagnosis with a follow-up and the pest protocol it starts


class SeedRefused(Exception):
    """A guard stopped the seed; the message says why."""


@dataclass(frozen=True)
class SeedResult:
    seeded: bool  # False: the demo marker was already there and nothing changed
    plants: int


def _placeholder(index: int, label: str) -> bytes:
    """A flat-coloured JPEG with a leaf-like ellipse: distinct per plant, so each hash differs."""
    hue = (index * 29) % 120
    image = Image.new("RGB", (800, 600), (40 + hue, 110 + hue // 2, 60 + (index * 7) % 50))
    ImageDraw.Draw(image).ellipse((200, 120, 600, 480), fill=(30, 90 + hue // 3, 40))
    ImageDraw.Draw(image).text((20, 20), label, fill=(255, 255, 255))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=80)
    return buffer.getvalue()


def _bundle(c: Container) -> ServicesBundle:
    return ServicesBundle(
        users=c.get(Users),
        household=c.get(Household),
        inventory=c.get(Inventory),
        care=c.get(Care),
        health=c.get(Health),
        notes=c.get(Notes),
        tasks=c.get(Tasks),
        photos=c.get(Photos),
        message_map=c.get(MessageMap),
    )


async def seed(settings: Settings, now: datetime, *, force: bool = False) -> SeedResult:
    """Seed the database under settings.data_dir. now is the end of the history (aware UTC)."""
    if settings.env == "production" and not force:
        raise SeedRefused(
            "ENV=production: this would add demo data to the live household; use --force"
        )
    if settings.admin_user_id != ADMIN_TELEGRAM_ID:
        raise SeedRefused(
            f"ADMIN_USER_ID must be {ADMIN_TELEGRAM_ID} (the demo admin); another admin would be demoted"
        )
    created = not settings.db_path.exists()  # only a file this run creates may be deleted later
    wipe = False  # an interrupted seed of our own database: delete the file, then start over
    clock = ManualClock(now - timedelta(days=HISTORY_DAYS))
    # The AI package wants a client. Seeding must never reach Claude: the fake is switched off, so a
    # call the engine tries on an event fails as "unavailable" and its delivery is retried later.
    client = FakeClaudeClient()
    client.set_available(False)
    app = build_app(settings, clock, None, client, packages=PACKAGES)
    c = app.container
    try:
        services = _bundle(c)
        state = c.state_for(PACKAGE)
        if settings.db_path.exists():  # look first, without migrating or starting anything
            if not migration_status(settings).at_head:
                raise SeedRefused(
                    "the database is not at the current migration: start the app once"
                )
            async with c.db.session() as session:
                marker = await state.get(session, MARKER_KEY)
            plants = await services.inventory.plants(include_archived=True)
            if isinstance(marker, dict) and marker.get("status") == "seeding":
                wipe = True
            elif marker is not None:
                return SeedResult(seeded=False, plants=len(plants))
            elif plants and not force:
                raise SeedRefused(
                    f"the database holds {len(plants)} plants and no demo marker: it is not a demo "
                    "database; use --force to try anyway"
                )
        if not wipe:
            await app.prepare()
            # Marked before the first write, only on a database this run created: an interrupted run
            # is then known to be ours and safe to delete. A database that was already there gets no mark.
            if created:
                async with c.db.transaction() as session:
                    await state.set(session, MARKER_KEY, {"status": "seeding"})
            await _seed(c, services, clock, now)
            async with c.db.transaction() as session:
                await state.set(session, MARKER_KEY, {"seeded_at": now.isoformat(), "version": 1})
            return SeedResult(seeded=True, plants=len(CANONICAL_HOUSEHOLD.plants))
    finally:
        await app.stop()
    _wipe_database(settings.db_path)
    return await seed(settings, now, force=force)


def _wipe_database(db_path: Path) -> None:
    for suffix in ("-wal", "-shm", ""):  # the database last: a crash never leaves a WAL without it
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)


async def _seed(c: Container, services: ServicesBundle, clock: ManualClock, now: datetime) -> None:
    app_events = c.events
    admin = await services.users.admin()
    alex = member_actor(admin.id, admin.role)
    try:
        ids = await load_household(services, alex)
    except Refused as exc:
        raise SeedRefused(f"the household cannot be loaded here ({exc.code})") from exc
    anna_member = await services.users.member_by_telegram_id(HELPER_TELEGRAM_ID)
    assert anna_member is not None
    actors: dict[str, Actor] = {
        "alex": alex,
        "anna": member_actor(anna_member.id, anna_member.role),
    }
    await app_events.drain()

    # One placeholder photo per plant, the day the history starts.
    clock.advance(timedelta(hours=1))
    for index, plant in enumerate(CANONICAL_HOUSEHOLD.plants):
        await services.photos.add(
            alex,
            PlantId(ids[plant.key]),
            _placeholder(index, plant.nickname),
            source=PhotoSource.timeline,
            operation_id=f"seed-demo-{plant.key}",
            view_type=ViewType.whole_plant,
        )

    # Two weeks of waterings and readings, every plant at its own pace, both people logging.
    for key, (cycles, interval, days_ago, who) in HISTORY.items():
        await seed_cycles(
            services,
            key,
            cycles,
            interval,
            now - timedelta(days=days_ago),
            actor=actors[who],
            clock=clock,
        )
    clock.set(now - timedelta(days=HISTORY_DAYS) + timedelta(hours=2))
    await services.care.log_intake_watering(
        alex, PlantId(ids[INTAKE_PLANT]), LastWateringBand.few_days
    )

    # The rest happens today. Events are delivered first so the engine has seen the history.
    clock.set(now)
    await app_events.drain()
    await services.health.record_diagnosis(
        SYSTEM,
        PlantId(ids[DIAGNOSED_PLANT]),
        DiagnosisContent(
            summary="Fine webbing under the fronds and pale stippling: spider mites.",
            causes=(
                DiagnosisCause(
                    issue=IssueKey.pests,
                    label="Spider mites",
                    evidence="Webbing at the frond bases and stippled leaves in the photo.",
                ),
            ),
            actions=(
                DiagnosisActionItem(
                    action=DiagnosisAction.isolate, wording="Keep it apart from other plants."
                ),
                DiagnosisActionItem(
                    action=DiagnosisAction.treat_pests,
                    wording="Rinse the fronds, then treat in rounds.",
                ),
            ),
            do_not=("Do not feed while it is weak.",),
            issue_key=IssueKey.pests,
            pest_type=PestType.spider_mites,
            risks_noticed=(StandingRiskKind.new_to_home,),
            suggested_status=None,
            follow_up=FollowUpSpec(
                due_in_days=2,
                observation=ObservationKind.same,
                what_to_look_for="Is the webbing back, and are new fronds clean?",
            ),
            staged_plan=None,
        ),
        analysis_id=None,
    )
    await app_events.drain()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="seed_demo.py", description="Seed a demo household.")
    parser.add_argument(
        "--force", action="store_true", help="skip the production and non-demo guards"
    )
    args = parser.parse_args(argv)
    try:
        settings = Settings(_env_file=None)
        result = asyncio.run(seed(settings, SystemClock().now(), force=args.force))
    except SettingsError as exc:
        print(f"seed_demo: {exc}", file=sys.stderr)
        return 2
    except SeedRefused as exc:
        print(f"seed_demo: refused: {exc}", file=sys.stderr)
        return 1
    print(f"seeded {result.plants} plants" if result.seeded else "already seeded: nothing changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
