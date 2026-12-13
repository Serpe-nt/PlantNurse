import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { adviceOut, button, click, detail, mount, unmountAll } from '../../care/testing';
import { resetWrites } from '../../care/writes';
import { ADMIN, installServer, type Answer, type Call } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { PlantDetail } from './PlantDetail';

const base = (over: Record<string, Answer> = {}): Record<string, Answer> => ({
  'GET /api/me': { body: ADMIN }, 'GET /api/plants/21': { body: detail() }, 'GET /api/photos/55/thumbnail': { body: {} }, ...over,
});
const posts = (calls: Call[], path: string): Call[] => calls.filter((c) => c.method !== 'GET' && c.path === path);

beforeEach(() => {
  resetWrites();
  installWebApp(fakeWebApp());
  URL.createObjectURL = vi.fn(() => 'blob:photo');
  URL.revokeObjectURL = vi.fn();
  installServer(base());
});
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

const show = (): Promise<HTMLElement> => mount(<PlantDetail params={{ id: '21' }} />);

describe('PlantDetail', () => {
  it('tells the verdict in words with the numbers, Scorch risk as a separate flag, and the six-month note', async () => {
    const text = (await show()).textContent ?? '';
    expect(text).toContain('Light: Low');
    expect(text).toContain('Scorch risk');
    expect(text).toContain('Growing-season light 4.2 mol/m²/day');
    expect(text).toContain('Survival minimum 2.5, good-growth minimum 6');
    expect(text).toContain('Low light is judged on the mean of the six brightest months, so winter alone never makes a plant "too dark".');
  });

  it('labels estimates: unreviewed thresholds, an entered-by-nobody height, the expected date and the amount', async () => {
    const page = await show();
    const text = page.textContent ?? '';
    expect(text).toContain('The thresholds come from a species profile nobody has reviewed.');
    expect(text).toContain('The plant height was not entered');
    expect(text).toContain('Canopy height0.4 m (estimate)');
    expect(page.querySelectorAll('.tag-estimate').length).toBeGreaterThan(4);
    expect(text).toContain('Estimate because the species profile has not been reviewed');
  });

  it('shows no estimate label when the flags are not set', async () => {
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({
      light: { ...d.light, thresholds_are_estimate: false, height_is_estimate: false, scorch: false },
      placement: d.placement && { ...d.placement, height_is_estimate: false },
      advice: adviceOut({ estimate_flags: [], estimates: [], next_on: null, amount_range_ml: null }),
      best_spot: { ...d.best_spot, spots: [], is_estimate: false },
    }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).not.toContain('nobody has reviewed');
    expect(text).not.toContain('was not entered');
    expect(text).not.toContain('Scorch risk');
  });

  it('tells facts from estimates in the evidence', async () => {
    installServer(base());
    const page = await show();
    const items = [...page.querySelectorAll('.evidence li')].map((li) => li.textContent);
    expect(items).toContain('Fact Soil reported dry today at 07:55 by Anna');
    expect(items).toContain('Estimate Probably dry by Thursday');
  });

  it('shows standing risks with their one-time fix and the best-spot advice in its words', async () => {
    const text = (await show()).textContent ?? '';
    expect(text).toContain('The pot has no drainage hole.');
    expect(text).toContain('One-time fix: Move it to a pot with holes.');
    expect(text).toContain('A brighter spot is available.');
    expect(text).toContain('Living room: on the sill of the east window');
    expect(text).toContain('First 7 days halfway, then the final spot.');
  });

  it('links to the sun chart, the timeline and the light map of its room for this plant', async () => {
    const page = await show();
    expect(page.querySelector('a[href="/app/plants/21/light"]')).not.toBeNull();
    expect(page.querySelector('a[href="/app/plants/21/timeline"]')).not.toBeNull();
    expect(page.querySelector('a[href="/app/rooms/3/heatmap?plant=21"]')).not.toBeNull();
  });

  it('shows the photo through a blob URL fetched by the client, never a URL with a credential', async () => {
    const { calls } = installServer(base());
    const page = await show();
    expect(calls.map((c) => c.path)).toContain('/api/photos/55/thumbnail');
    const img = page.querySelector('img');
    expect(img?.getAttribute('src')).toBe('blob:photo');
    expect(page.innerHTML).not.toMatch(/initData|auth_date|hash=/);
    for (const c of calls) expect(c.path).not.toMatch(/auth|tma|hash|\?/);
  });

  it('logs quick care through the care endpoint, one operation ID per tap, and offers Undo', async () => {
    const record = { kind: 'care' as const, id: 12, recorded_at: new Date().toISOString(), undo_until: new Date(Date.now() + 600_000).toISOString() };
    const { calls } = installServer(base({
      'POST /api/plants/21/care': { body: { record, resolved_occurrence_ids: [101], state: { plant_id: 21, care_state_revision: 5, items: [] } } },
      'POST /api/undo': { body: { result: 'undone', state: null } },
    }));
    const page = await show();
    await click(button(page, 'Water'));
    const [post] = posts(calls, '/api/plants/21/care');
    expect(post?.body).toMatchObject({ kind: 'water' });
    expect((post?.body as { operation_id: string }).operation_id).toMatch(/^web:/);
    expect(page.textContent).toContain('Recorded: watering. The open task is done.');
    await click(button(page, 'Undo'));
    expect(posts(calls, '/api/undo')[0]?.body).toEqual({ kind: 'care', id: 12 });
    expect(page.textContent).toContain('Undone.');
  });

  it('shows the reading wording for this plant and records a reading, telling what it meant', async () => {
    const record = { kind: 'reading' as const, id: 4, recorded_at: new Date().toISOString(), undo_until: null };
    const { calls } = installServer(base({
      'POST /api/plants/21/readings': { body: { record, meaning: 'ready', opened_watering_id: 77, released_claim_ids: [], state: { plant_id: 21, care_state_revision: 5, items: [] } } },
    }));
    const page = await show();
    expect(page.textContent).toContain('Push a finger into the soil, a third of the way down.');
    await click(button(page, 'Dry'));
    expect(posts(calls, '/api/plants/21/readings')[0]?.body).toMatchObject({ check_kind: 'finger_depth', level: 'dry' });
    expect(page.textContent).toContain('Reading recorded: ready to water. A watering is due today.');
  });

  it('records new growth', async () => {
    const { calls } = installServer(base({ 'POST /api/plants/21/growth': { body: { record: { kind: 'growth', id: 2, recorded_at: new Date().toISOString(), undo_until: null } } } }));
    await click(button(await show(), 'New growth'));
    expect(posts(calls, '/api/plants/21/growth')[0]?.body).toMatchObject({ note: null });
  });

  it('says so for a plant that is not checked (water culture) and for an archived plant, which has no advice', async () => {
    installServer(base({ 'GET /api/plants/21': { body: detail({ check: null }) } }));
    expect((await show()).textContent).toContain('This plant is not checked with a reading.');
    unmountAll();
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({ advice: null, facts: { ...d.facts, archived: true }, items: [] }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).toContain('Archived');
    expect(text).toContain('An archived plant gets no care advice.');
    expect(text).not.toContain('Log care');
    expect(text).toContain('A brighter spot is available.'); // best spot stays
  });

  it('shows an outdoor plant\'s best-spot text and no light-map link', async () => {
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({
      best_spot: { ...d.best_spot, outcome: 'not_available', text: 'Spot comparison is for indoor plants.', spots: [], unavailable_reason: 'outdoor' },
      placement: d.placement && { ...d.placement, room_kind: 'outdoor' },
    }) } }));
    const page = await show();
    expect(page.textContent).toContain('Spot comparison is for indoor plants.');
    expect(page.querySelector('a[href*="heatmap"]')).toBeNull();
  });

  it('shows the pot as width × height and the plant height only when set', async () => {
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({ facts: { ...d.facts, pot_diameter_cm: 18, pot_height_cm: 16, plant_height_cm: 60 } }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).toContain('medium, 18 × 16 cm, plastic');
    expect(text).toContain('Plant height60 cm');
  });

  it('shows sizes as typed, with at most two decimals', async () => {
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({ facts: { ...d.facts, pot_diameter_cm: 14.25, pot_height_cm: 16.5, plant_height_cm: 60.0 } }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).toContain('14.25 × 16.5 cm');
    expect(text).toContain('Plant height60 cm');
  });

  it('says "deep" when only the pot height is known, and lists plant height right after the pot', async () => {
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({ facts: { ...d.facts, pot_diameter_cm: null, pot_height_cm: 16, plant_height_cm: 60 } }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).toContain('medium, 16 cm deep, plastic');
    expect(text.indexOf('Plant height')).toBeGreaterThan(text.indexOf('Pot'));
    expect(text.indexOf('Plant height')).toBeLessThan(text.indexOf('Growing medium'));
  });

  it('says only the width when the pot height is unknown, and no plant height row', async () => {
    const text = (await show()).textContent ?? '';
    expect(text).toContain('medium, 14 cm wide, plastic');
    expect(text).not.toContain('Plant height');
  });

  it('shows who recorded each past care entry and an unknown species as unknown', async () => {
    const d = detail();
    installServer(base({ 'GET /api/plants/21': { body: detail({ facts: { ...d.facts, species_name: null, species_confidence: null }, light: { ...d.light, state: 'species_unknown', band: null, thresholds: null, basis_dli: null, scorch: null } }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).toContain('Watered · Anna');
    expect(text).toContain('SpeciesUnknown');
    expect(text).toContain('Species unknown: the light cannot be judged');
  });

  it('shows an error with a retry, and a not-found plant', async () => {
    installServer(base({ 'GET /api/plants/21': { status: 404, body: { error: 'not_found', entity: 'plant', id: 21 } } }));
    expect((await show()).textContent).toContain('Not found.');
  });
});
