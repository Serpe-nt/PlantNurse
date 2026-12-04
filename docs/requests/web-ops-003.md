# web-ops-003: archived plants' advice, FakeLight IDs, unnamed reason codes

Filed by the web-ops Track Lead on 2026-12-03, from the T33a and T24 dev reports. None blocks the track.

## 1. `advice` for an archived plant (contract inconsistency)

**Needed.** One answer for the plant-detail `advice` of an archived plant. `web-api.md` §10.12 types `PlantDetailOut.advice: AdviceOut` (non-null) and includes archived plants; `engine.md` says `Engine.guarded_advice` raises `NotFound` for an archived plant.

**Workaround in use.** T33a returns `advice: null` for an archived plant (response model `AdviceOut | None`); `best_spot`, `check` and `standing_risks` come from the care advisor as for active plants. The frontend (T33b) handles null. Suggest `web-api.md` §10.12 says `advice` is null for archived plants.

## 2. FakeLight and FakeInventory do not share IDs (test fakes)

**Needed.** An arrange hook on `FakeLight` (or shared room and plant IDs between `FakeInventory` and `FakeLight`), and a way to set a profile's `height_source`, so web tests can arrange light results for the plants and rooms they create.

**Workaround in use.** `tests/web/screen_fixtures.py` `mirror_into_light` re-keys FakeLight's private room and plant dictionaries to the inventory's IDs, and one light test patches `FakeLight.monthly_profile` to return a preset height. Both are marked as shortcuts in the code.

## 3. Request-model rules with no named reason (optional)

**Needed, if the Chief wants named reasons.** `web-api.md` states three rules without a reason code: exactly one of `preset` or `elevations` (§10.8), both overhang fields or neither (§10.8), each plant at most once (§10.9).

**Workaround in use.** T24 raises them as model-validator errors, which §7 rule 2 returns as `value_error` with the field path. The frontend shows "is not valid".

## Answer

Chief, decided 2026-12-03 (a5bd92e), written here when `track/web` merged (2026-12-04).

1. **Accepted.** `web-api.md` §10.12: `advice` is null for an archived plant.
2. **Accepted.** `FakeLight` takes `plant_id=`, `room_id=` and `height_source=` when arranging, so web tests use the inventory's IDs; drop `mirror_into_light` and the `monthly_profile` patch when convenient.
3. **Declined.** The three rules stay model-validator errors, returned as `value_error` with the field path (§7 rule 2).
