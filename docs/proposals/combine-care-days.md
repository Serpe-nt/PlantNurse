# Proposal: combine neighbouring care days (not built; waiting for the owner)

Status: approved by the owner on 2026-12-15 with choice 2(b) (early items in care messages only; the Today list shows them from their due day). The binding wording is now in `docs/contracts/care-rules.md` §7 rule 2 and §10, `engine.md` §4 rule 1, `services.md` (`Occurrence.on_today_list`), `bot-framework.md` and `web-api.md`; this file keeps the reasoning and numbers.

## Problem
A household that does every item on time still gets a care message on 40 of 60 days (noise probe, perfect run, 11 plants, 2027-10-12 to 2027-12-10).

## Cause
A decision or estimator watering exists only from its due day. Before the plant is ready the decision is `skip` with `due_on` set to the ready day (`engine/evaluation/decide.py:79-84`), and care-window sync drops every skip (`engine/care_windows/planner.py:171-172`). So a watering whose window opens a day early can never ride along on a care day that falls inside that window; it makes its own care day at its latest day. In the perfect run, 79 of 79 waterings were created on their due day, and 73 of them had an earlier window day.

## Proposed rule
Care-rules §10, `decision` row, added sentence:

> A skip that no guard made (the plant is not due yet) gives the same item from the earliest day of the window `window_for` gives for the decision's due day: a watering, or a check where the guarded advice asks for a check first. So every decision watering and check exists from its earliest window day. One that no longer applies, or whose new window has not opened, is superseded.

`engine.md` §4 rule 1 gets the same sentence. Care-rules §7 rule 1 does not change: once items exist from their earliest day, its latest-day trigger already picks the fewest care days the windows allow. The §6 windows do not change. Rows 3 and 4 (stressed or critical plants, drought-tolerant plants) never open before the due day, so those plants are never watered early.

## Numbers (prototype, estimator path, AI advisor off)

| Run | Care days | Items per message (mean / max) | Evening reminders | Waterings done early (average / moisture-loving) | Watering before its window, drought-tolerant early, stressed early |
|---|---|---|---|---|---|
| Perfect, today | 40 | 8.4 / 53 | 0 | 0 / 0 | 0, 0, 0 |
| Perfect, combined | 21 | 16.2 / 55 | 0 | 14 / 17 | 0, 0, 0 |
| Standard (2 plants ignored), today | 48 | 11.4 / 21 | 23 | 0 / 0 | 0, 0, 0 |
| Standard, combined | 40 | 11.7 / 21 | 16 | 28 / 32 | 0, 0, 0 |

Two more seeds of the standard run: 47 and 49 care days today, 37 and 42 combined. In the standard run, the days made only by a must-do item of a plant someone looks after fall from 39 to 19; the rest are the ignored plants' waterings, which never lapse. The maximum of 53 to 55 items is the first message after setup, which stays as it is (owner decision 2026-12-15).

With silent later pages (built 2026-12-15), notifications follow care days: today each page notifies, which is why the prototype's sent messages per member barely fell (51 to 48).

## Risks
1. **Watering at the early edge.** The next cycle counts from the actual watering, so a plant watered a day early every time runs about a day short per cycle. In the standard run, average-class waterings rose about 30% and moisture-loving about 12% (one Monstera's gap went from 7.1 to 5.4 days). This stays inside the §6 windows, which already allow one day early for these classes. 23 of 60 early waterings happened on days with no care message, because members also work from the Today list.
2. **A duplicate watering after a same-day watering** (found by the prototype, present today too). A re-evaluation in the middle of a member's batch can re-create a watering item from a decision made before the watering. Combining roughly doubles how often that happens. It is a bug, fixed before any combining work (P3).
3. **A due date that moves after the early item exists** (AI advisor path, not measured): the item is re-dated or superseded by the normal sync.
4. **Kind of the early item.** It must come from `Engine.guarded_advice` (check first versus water), not from the plant's status alone.

## Choices for the owner
1. Build combining as proposed?
2. Where should early items appear?
   - (a) Everywhere from their earliest day, including the Today list.
   - (b) In a care message from their earliest day, but on the Today list only from their due day. This keeps most of the saving and lowers the early-watering bias.

## Size
One function in `engine/care_windows/planner.py` (about 20 lines), new engine tests, an e2e test, and the two contract sentences. Choice 2(b) adds a rule to the Today list (bot and web). The prototype diff follows.

## Appendix: prototype diff (against 511b3b1)

```diff
diff --git a/src/plantnurse/engine/care_windows/planner.py b/src/plantnurse/engine/care_windows/planner.py
index 2bbef91..90fec97 100644
--- a/src/plantnurse/engine/care_windows/planner.py
+++ b/src/plantnurse/engine/care_windows/planner.py
@@ -17,7 +17,7 @@ from plantnurse.config import DEFAULTS
 from plantnurse.container import Container
 from plantnurse.domain import events as ev
 from plantnurse.domain.actor import SYSTEM, Actor
-from plantnurse.domain.engine import DecisionStore, Engine, EvaluationState
+from plantnurse.domain.engine import Decision, DecisionStore, Engine, EvaluationState
 from plantnurse.domain.enums import (
     CHORE_KINDS as DOMAIN_CHORE_KINDS,
 )
@@ -168,15 +168,18 @@ class Planner:
         want: _Want | None = None
         if decision is not None:
             kinds = {DecisionAction.water: watering, DecisionAction.check_first: check}
-            if decision.action not in kinds:
-                return "drop"  # skip or alert: no watering or check task
-            kind = kinds[decision.action]
-            want = _Want(
-                kind,
-                decision.due_on,
-                f"engine:decision:{decision.id}:{kind.value}",
-                f"decision:{decision.id}",
-            )
+            if decision.action in kinds:
+                kind = kinds[decision.action]
+                want = _Want(
+                    kind,
+                    decision.due_on,
+                    f"engine:decision:{decision.id}:{kind.value}",
+                    f"decision:{decision.id}",
+                )
+            else:  # skip or alert: no item, unless a "not yet" skip's window has opened
+                want = await self._early(plant, decision, today)
+                if want is None:
+                    return "drop"
         elif floor is not None and mine:  # a healthy plant's open item, after "Not yet"
             want = _Want(mine[0].kind, mine[0].due_on, None)
         if want is not None and floor is not None and floor[0] > want.due:
@@ -189,6 +192,22 @@ class Planner:
             )
         return want
 
+    async def _early(self, plant: Plant, decision: Decision, today: date) -> _Want | None:
+        """A "not yet" skip (no guard behind it) whose window has opened: the item exists from its earliest
+        day, so a care day inside the window can take it (care-rules.md 7.1, 10). Zero-width and
+        drought-tolerant windows never open before the due day, so those never come early."""
+        if decision.action is not DecisionAction.skip or decision.guard_overrides:
+            return None
+        if decision.due_on <= today:
+            return None
+        troubled = await self._troubled(plant.id)  # the guard will ask for a check first
+        kind = self._check_kind(plant) if troubled else self._watering_kind(plant)
+        win = await self.part.window_for(kind, TaskOrigin.decision, plant.id, decision.due_on)
+        if win.earliest_on > today:
+            return None
+        key = f"engine:decision:{decision.id}:{kind.value}"
+        return _Want(kind, decision.due_on, key, f"decision:{decision.id}")
+
     async def _drop_stale(
         self, plant_id: PlantId, open_: tuple[Occurrence, ...]
     ) -> tuple[Occurrence, ...]:
```
