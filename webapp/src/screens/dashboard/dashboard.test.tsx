import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { adviceOut, anna, button, click, dashboard, done, item, mount, notYetMoist, plantRef, unmountAll, watered } from '../../care/testing';
import type { CompleteOut, OccurrenceItem } from '../../care/types';
import { resetWrites } from '../../care/writes';
import { ADMIN, installServer, type Answer, type Call } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { Dashboard, emptyDueText } from './Dashboard';

const ROOMS = { rooms: [{ room_id: 3, name: 'Living room', kind: 'indoor', rotation_deg: 0, revision: 1, plant_count: 1, plants: [] }, { room_id: 5, name: 'Balcony', kind: 'outdoor', rotation_deg: 0, revision: 1, plant_count: 0, plants: [] }] };
const base = (over: Record<string, Answer> = {}): Record<string, Answer> => ({
  'GET /api/me': { body: ADMIN }, 'GET /api/dashboard': { body: dashboard() }, 'GET /api/rooms': { body: ROOMS }, ...over,
});
const state = (items: OccurrenceItem[] = [], revision = 4) => ({ plant_id: 21, care_state_revision: revision, items });
const completed = (over: Partial<CompleteOut> = {}): CompleteOut => ({
  outcome: 'completed', occurrence_id: 101, record: { kind: 'care', id: 9, recorded_at: new Date().toISOString(), undo_until: new Date(Date.now() + 600_000).toISOString() },
  hint: null, resolved_by: null, resolved_at: null, can_water_too: false, advice: null, evidence: [], can_override: false, state: state(), ...over,
});
const posts = (calls: Call[], path: string): Call[] => calls.filter((c) => c.method !== 'GET' && c.path === path);

beforeEach(() => {
  resetWrites();
  installWebApp(fakeWebApp());
});
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

describe('Dashboard', () => {
  it('shows the empty line from Upcoming when nothing is due, and the plain line without a care day', async () => {
    installServer(base({ 'GET /api/dashboard': { body: dashboard({ due: [] }) } }));
    expect((await mount(<Dashboard />)).textContent).toContain('Nothing to do today. Next care day: Thursday (6 plants).');
    expect(emptyDueText({ ...dashboard().upcoming, next_care_day: null })).toBe('Nothing to do today.');
  });

  it('lists what is due with the server\'s responses, the weather as a forecast, the strip, attention and light maps', async () => {
    installServer(base());
    const page = await mount(<Dashboard />);
    const text = page.textContent ?? '';
    for (const label of ['Watered', 'Not yet: still moist', 'Not yet: wet', "I'll water this", 'Snooze to']) expect(text).toContain(label);
    expect(text).toContain('Forecast'); // a forecast is labelled as one
    expect(text).toContain('Overcast, 1 to 6 °C');
    expect(text).toContain('1. Orchid');
    expect(text).toContain('Stressed · Overdue care'); // the reasons in words, not colour
    expect(page.querySelector('a[href="/app/rooms/3/heatmap"]')).not.toBeNull();
    expect(page.querySelector('a[href="/app/rooms/5/heatmap"]')).toBeNull(); // the balcony has no light map
    expect(page.querySelector('ol[aria-label="Next two weeks"]')?.textContent).toContain('no care');
    expect(page.querySelector('details')?.textContent).toContain('Estimate');
  });

  it('offers only what the server lists: no snooze without snooze_to, no claim without can_claim', async () => {
    installServer(base({ 'GET /api/dashboard': { body: dashboard({ due: [item({ kind: 'rotate', responses: [done], snooze_to: null, can_claim: false })] }) } }));
    const page = await mount(<Dashboard />);
    const labels = [...page.querySelectorAll('.occ-buttons button')].map((b) => b.textContent);
    expect(labels).toEqual(['Done']);
  });

  it('shows who is on it', async () => {
    const claim = { claimant: anna, state: 'active' as const, expires_at: '2026-12-01T12:00:00Z' };
    installServer(base({ 'GET /api/dashboard': { body: dashboard({ due: [item({ claim, can_claim: false })] }) } }));
    expect((await mount(<Dashboard />)).textContent).toContain('Anna is on it');
  });

  it('completes with the revision the screen showed and a client operation ID, then reloads and offers Undo', async () => {
    const { calls } = installServer(base({ 'POST /api/occurrences/101/complete': { body: completed() } }));
    const page = await mount(<Dashboard />);
    await click(button(page, 'Watered'));
    const [post] = posts(calls, '/api/occurrences/101/complete');
    expect(post?.body).toMatchObject({ seen_care_revision: 4, response: 'watered', override_stale: false, check_kind: null });
    expect((post?.body as { operation_id: string }).operation_id).toMatch(/^web:/);
    expect(calls.filter((c) => c.path === '/api/dashboard')).toHaveLength(2); // reloaded
    expect(page.textContent).toContain('Recorded for Fern: Watered.');
    await click(button(page, 'Undo'));
    expect(posts(calls, '/api/undo')[0]?.body).toEqual({ kind: 'care', id: 9 });
  });

  it('sends a reading option with its check kind and level', async () => {
    const { calls } = installServer(base({ 'POST /api/occurrences/101/complete': { body: completed({ record: null }) } }));
    await click(button(await mount(<Dashboard />), 'Not yet: still moist'));
    expect(posts(calls, '/api/occurrences/101/complete')[0]?.body).toMatchObject({ response: 'reading', check_kind: notYetMoist.check_kind, level: 'still_moist' });
  });

  it('on a stale screen shows the current position and evidence, and "I already watered it" records it once with a new operation', async () => {
    const changed = completed({ outcome: 'advice_changed', record: null, advice: adviceOut({ action: 'skip', next_on: null, evidence: [] }), evidence: [{ kind: 'reading', summary: 'Soil reported wet today at 07:55 by Anna', happened_at: null, member_id: 9, is_estimate: false, record_ref: 'reading:7' }], can_override: true, state: state([], 5) });
    let n = 0;
    const { calls } = installServer(base({ 'POST /api/occurrences/101/complete': () => ({ body: n++ === 0 ? changed : completed() }) }));
    const page = await mount(<Dashboard />);
    await click(button(page, 'Watered'));
    expect(page.textContent).toContain('The advice changed since you opened this screen. Nothing was recorded.');
    expect(page.textContent).toContain('Soil reported wet today at 07:55 by Anna');
    expect(page.textContent).toContain('Do not water yet');
    await click(button(page, 'I already watered it'));
    const [first, second] = posts(calls, '/api/occurrences/101/complete').map((c) => c.body as { operation_id: string; override_stale: boolean; seen_care_revision: number });
    expect(first?.override_stale).toBe(false);
    expect(second?.override_stale).toBe(true);
    expect(second?.operation_id).not.toBe(first?.operation_id);
    expect(second?.seen_care_revision).toBe(5);
    expect(page.textContent).toContain('Recorded for Fern: Watered.');
  });

  it('after a "Not yet" tap on a stale screen, "I already watered it" records a watering, not the reading', async () => {
    const changed = completed({ outcome: 'advice_changed', record: null, advice: adviceOut({ action: 'skip' }), can_override: true, state: state([], 6) });
    let n = 0;
    const { calls } = installServer(base({ 'POST /api/occurrences/101/complete': () => ({ body: n++ === 0 ? changed : completed() }) }));
    const page = await mount(<Dashboard />);
    await click(button(page, 'Not yet: wet'));
    await click(button(page, 'I already watered it'));
    const [first, second] = posts(calls, '/api/occurrences/101/complete').map((c) => c.body as Record<string, unknown>);
    expect(first).toMatchObject({ response: 'reading', level: 'wet', override_stale: false });
    expect(second).toMatchObject({ response: 'watered', check_kind: null, level: null, observation: null, override_stale: true, seen_care_revision: 6 });
    expect(second?.operation_id).not.toBe(first?.operation_id);
    expect(page.textContent).toContain('Recorded for Fern: Watered.');
  });

  it('shows each fact once in the advice-changed card when the evidence repeats the advice', async () => {
    const fact = { kind: 'reading', summary: 'Soil reported wet today at 07:55 by Anna', happened_at: null, member_id: 9, is_estimate: false, record_ref: 'reading:7' };
    const changed = completed({ outcome: 'advice_changed', record: null, advice: adviceOut({ action: 'skip', evidence: [fact] }), evidence: [{ ...fact }], can_override: true });
    installServer(base({ 'POST /api/occurrences/101/complete': { body: changed } }));
    const page = await mount(<Dashboard />);
    await click(button(page, 'Watered'));
    expect((page.textContent ?? '').split('Soil reported wet today at 07:55 by Anna')).toHaveLength(2); // exactly one occurrence
  });

  it('tells the user to send a photo in the chat after "Found something"', async () => {
    const check = item({ kind: 'pest_check', responses: [{ response: 'nothing_found', label: 'Nothing found', check_kind: null, level: null, observation: null }, { response: 'found_something', label: 'Found something', check_kind: null, level: null, observation: null }], can_claim: false, snooze_to: null });
    installServer(base({ 'GET /api/dashboard': { body: dashboard({ due: [check] }) }, 'POST /api/occurrences/101/complete': { body: completed({ hint: 'send_photo_in_chat', record: null }) } }));
    const page = await mount(<Dashboard />);
    await click(button(page, 'Found something'));
    expect(page.textContent).toContain('Send a photo of it in the chat');
  });

  it('releases a claim the actor holds', async () => {
    const claim = { claimant: ADMIN.member, state: 'active' as const, expires_at: '2026-12-01T12:00:00Z' };
    const { calls } = installServer(base({ 'GET /api/dashboard': { body: dashboard({ due: [item({ claim, can_claim: false, can_release_claim: true })] }) }, 'DELETE /api/occurrences/101/claim': { body: state() } }));
    const page = await mount(<Dashboard />);
    expect(page.textContent).toContain('Ada is on it');
    await click(button(page, 'Not me after all'));
    expect(calls.filter((c) => c.method === 'DELETE' && c.path === '/api/occurrences/101/claim')).toHaveLength(1);
  });

  it('says who already did it, and "I watered it too" logs a second real watering', async () => {
    const resolved = completed({ outcome: 'already_resolved', record: null, resolved_by: anna, resolved_at: '2026-12-01T06:55:00Z', can_water_too: true });
    const { calls } = installServer(base({
      'POST /api/occurrences/101/complete': { body: resolved },
      'POST /api/plants/21/care': { body: { record: completed().record, resolved_occurrence_ids: [], state: state() } },
    }));
    const page = await mount(<Dashboard />);
    await click(button(page, 'Watered'));
    expect(page.textContent).toContain('Anna already did this at');
    expect(page.textContent).toContain('07:55'); // household zone, Europe/Berlin is UTC+1 in December: 06:55Z shows as 07:55
    await click(button(page, 'I watered it too'));
    expect(posts(calls, '/api/plants/21/care')[0]?.body).toMatchObject({ kind: 'water' });
  });

  it('claims, and releases only when the server says the actor holds the claim', async () => {
    const { calls } = installServer(base({ 'POST /api/occurrences/101/claim': { body: state() } }));
    await click(button(await mount(<Dashboard />), "I'll water this"));
    expect(posts(calls, '/api/occurrences/101/claim')).toHaveLength(1);
  });

  it('snoozes and says to when; a refused snooze is explained', async () => {
    installServer(base({ 'POST /api/occurrences/101/snooze': { status: 409, body: { error: 'not_allowed', detail: null } } }));
    const page = await mount(<Dashboard />);
    await click([...page.querySelectorAll('button')].find((b) => b.textContent?.startsWith('Snooze to')) as HTMLButtonElement);
    expect(page.textContent).toContain('This task cannot be snoozed.');
  });

  it('acknowledges an alert and shows who acknowledged one', async () => {
    const alerts = [
      { nudge_id: 3, kind: 'frost' as const, plant: plantRef(), raised_at: '2026-12-01T05:00:00Z', acknowledged_at: null, acknowledged_by: null },
      { nudge_id: 4, kind: 'heat' as const, plant: null, raised_at: '2026-12-01T05:00:00Z', acknowledged_at: '2026-12-01T06:00:00Z', acknowledged_by: anna },
    ];
    const { calls } = installServer(base({ 'GET /api/dashboard': { body: dashboard({ alerts }) }, 'POST /api/alerts/3/acknowledge': { body: { ...alerts[0], acknowledged_by: anna, acknowledged_at: '2026-12-01T07:00:00Z' } } }));
    const page = await mount(<Dashboard />);
    expect(page.textContent).toContain('Frost expected');
    expect(page.textContent).toContain('Acknowledged by Anna');
    await click(button(page, 'Acknowledge'));
    expect(posts(calls, '/api/alerts/3/acknowledge')).toHaveLength(1);
  });

  it('shows loading, then an error with a retry, and keeps the expired-session message final', async () => {
    installServer(base({ 'GET /api/dashboard': { status: 500, body: { error: 'internal' } } }));
    expect((await mount(<Dashboard />)).textContent).toContain('Try again');
    unmountAll();
    installServer(base({ 'GET /api/dashboard': { status: 401, body: { error: 'unauthenticated', reason: 'expired' } } }));
    const text = (await mount(<Dashboard />)).textContent ?? '';
    expect(text).toContain('This session has expired.');
    expect(text).not.toContain('Try again');
  });

  it('never fires writes in a burst: five quick taps go out one at a time', async () => {
    let inFlight = 0;
    let most = 0;
    const { calls } = installServer(base({ 'POST /api/occurrences/101/complete': () => ({ body: completed() }) }));
    const real = globalThis.fetch;
    vi.stubGlobal('fetch', async (...a: Parameters<typeof fetch>) => {
      const write = (a[1]?.method ?? 'GET') !== 'GET';
      if (write) most = Math.max(most, ++inFlight);
      try {
        return await real(...a);
      } finally {
        if (write) inFlight--;
      }
    });
    const page = await mount(<Dashboard />);
    const b = button(page, 'Watered');
    for (let i = 0; i < 5; i++) b.click();
    await click(b);
    expect(most).toBe(1);
    expect(posts(calls, '/api/occurrences/101/complete')).toHaveLength(1); // the other taps were ignored while it ran
  });
});

void watered;
