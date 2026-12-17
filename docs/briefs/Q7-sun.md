# Q7-sun: QA round 7 fixes

Confirmed findings from the 500-agent QA round (2026-12-16). Each was reproduced or shown in the code by a verifier. Fix each at its root, in the narrowest place that is correct.

## You own
- `src/plantnurse/render/**`
- `src/plantnurse/weather/**`
- `tests/render/**`
- `tests/weather/**`

## Read
`CLAUDE.md`, the contracts each finding names, `docs/contracts/i18n.md` for any text change.

## Findings
### render_timing-1: Photo deleted while its card is still drawing leaves the deleted photo's cache row and PNG on disk
- Where: `src/plantnurse/render/service.py`
- Contract: docs/contracts/render.md rule 12 (photo_deleted: every cache entry whose attachment_ids hold that attachment loses its row and file); rule 1 (flow)
- What: RenderService._serve resolves the input (including attachment ids and photo sources) before taking the draw slot. If photo_deleted runs while the draw is in progress, on_photo_deleted finds no row for that attachment and removes nothing. _serve then writes the PNG (which contains the deleted photo's pixels) and calls _store.add with attachment_ids=[7]. The row and file survive until the 30-day prune job, so a deleted photo is still on disk and still referenced by a cache row. The handler never runs again for that attachment, so nothing removes it sooner. Fix idea: after the draw, re-check that the attachments still exist (or check a deletion tombstone) before writing and inserting, or discard the entry when on_photo_deleted has run for one of its attachments.
- Repro: tests/e2e/qa7/render_timing/test_qa7_render_timing_1.py: start a harness, make the draw block on a threading.Event, start svc._serve(plant_card, Resolved(..., attachments=(AttachmentId(7),))) as a task, await on_photo_deleted(PhotoDeletedEvent(attachment_id=7, ...)), release the draw, then inspect the store and the file. Run: uv run pytest -q -x tests/e2e/qa7/render_timing/test_qa7_render_timing_1.py
- Evidence: AssertionError: deleted photo 7 still cached: rows=['b73953e1535134702387c7a82d067f6d1a371b030828fa181322be2466d89e2a'] file=/tmp/pytest-of-vaka/pytest-1028/test_photo_deleted_during_draw0/data/render/b7/b73953e1535134702387c7a82d067f6d1a371b030828fa181322be2466d89e2a.png (exists=True). Test fails on current code.
- Scratch test: tests/e2e/qa7/render_timing/test_qa7_render_timing_1.py
- Verifier (severity low): Real race: _serve resolves input, draws, then inserts the row. A photo_deleted handled during the draw finds no row, so the later row and PNG keep the deleted photo until the 30-day prune. Rule 12 intends the file and row gone. The window is only the draw duration and needs a concurrent delete, so impact is small.
- Suggested fix: Re-check after the draw and before store.add. Keep an in-memory set of attachment ids and plant ids deleted or purged since the draw began, filled by on_photo_deleted and on_plant_purged. If the input touches one, delete the temp file and skip the insert. Or take a per-service asyncio lock around draw plus add that the two handlers also take.

### weather_contract-1: Outdoor slab shades a plant whose canopy is above the slab underside (beam fully blocked)
- Where: `src/plantnurse/weather/outdoor.py`:26
- Contract: light-weather.md section 2.8 (Slab: 'a horizontal opaque plane at z = slab_height_m covering y in [0, slab_depth_m]') and section 3.2 (beam reaches a point when the ray toward the sun misses the slab)
- What: outdoor_point_of() passes OutdoorSlab(max(setup.slab_height_m - canopy, 0.0), depth). When the canopy is at or above the slab underside, the height is clamped to 0, and the light library's _slab_blocked (src/plantnurse/light/outdoor.py ~line 117-122) then treats every upward ray from the plant within the slab reach as blocked (t = 0, so distance + 0 <= depth). A plant above the slab plane is never shaded by it per the contract, but the code reports zero beam for it. Effect: an outdoor plant with canopy_height_m >= slab_height_m (default slab 2.5 m, presets.OUTDOOR_SLAB_HEIGHT_M) gets no direct sun, which feeds into light verdicts, sun-hour counts, and the heat alert (beam_reaches). Triggers only for tall plants or low overhangs, so the impact is narrow.
- Repro: Run tests/e2e/qa7/weather_contract/test_qa7_weather_contract_1.py: room with slab_above=True, slab_height_m=2.1, slab_depth_m=1.0, rotation 0, placement y=0.8, canopy 2.5; sun azimuth 0, elevation 40. Expected beam_reaches True; current code returns False. Control with canopy 0.5 returns True.
- Evidence: FAILED test_slab_below_canopy_does_not_block_sun: assert False is True; where False = beam_reaches(OutdoorPoint(..., distance_m=0.8, canopy_height_m=2.5, slab=OutdoorSlab(height_above_canopy_m=0.0, depth_m=1.0), ...), array([0.]), array([40.])). 1 failed in 0.43s.
- Scratch test: tests/e2e/qa7/weather_contract/test_qa7_weather_contract_1.py
- Verifier (severity low): outdoor_point_of clamps slab height above canopy to 0 when canopy >= slab height; light _slab_blocked then gives t=0 and blocks every upward ray within slab depth. Contract 2.8 says the slab is a plane at z=slab_height, so a canopy above it is not shaded.
- Suggested fix: In outdoor_point_of, set slab to None when setup.slab_height_m <= canopy (canopy at or above the slab plane), else pass slab_height_m - canopy.


## Rules
- Every finding gets a regression test in your own tests folder that fails before your fix and passes after. The scratch tests under `tests/e2e/qa7/` are evidence only: read them, do not edit or rely on them (they are deleted after this round). If a regression can only be shown through the e2e harness, say so under Requests and name the scratch test.
- If you judge a finding wrong after reading the code and contracts, do not change code for it: say why under Deviations, citing the contract.
- English output stays as it is except where the finding is about wrong English. Ukrainian texts follow `i18n.md` §7; the apostrophe is ʼ.
- Existing tests: change an assertion only when the finding shows the asserted behaviour is the defect; list each such change under Deviations.
- `make check-scope PKG=render` and `make check-scope PKG=weather`, each run.
- Finish with the dev report format from CLAUDE.md.
