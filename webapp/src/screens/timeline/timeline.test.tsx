import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { anna, click, mount, unmountAll } from '../../care/testing';
import type { TimelineOut } from '../../care/types';
import { ADMIN, installServer } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { Timeline } from './Timeline';

const photo = (id: number, at: string) => ({ type: 'photo' as const, happened_at: at, attachment_id: id, source: 'chat', view_type: 'whole_plant', uploader: anna });
const TIMELINE: TimelineOut = {
  plant_id: 21, truncated: false,
  items: [
    photo(61, '2026-10-02T09:00:00Z'),
    { type: 'status', happened_at: '2026-10-05T09:00:00Z', old_status: 'healthy', new_status: 'stressed', source: 'diagnosis', reason: 'Yellow leaves', member: null },
    photo(62, '2026-11-02T09:00:00Z'),
    { type: 'care', happened_at: '2026-11-03T09:00:00Z', entry: { record: { kind: 'care', id: 3, recorded_at: '2026-11-03T09:00:00Z', undo_until: null }, kind: 'water', happened_at: '2026-11-03T09:00:00Z', approximate: false, origin: 'app', member: anna, recorded_by: anna, occurrence_id: null, amount_ml: null, strength: null, check_result: null } },
    { type: 'status', happened_at: '2026-11-10T09:00:00Z', old_status: 'stressed', new_status: 'healthy', source: 'review', reason: null, member: null },
  ],
};
const seen: { url: string; authorization: string | null }[] = [];
let created: string[] = [];

beforeEach(() => {
  seen.length = 0;
  created = [];
  installWebApp(fakeWebApp());
  installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/plants/21/timeline': { body: TIMELINE }, 'GET /api/photos/61/thumbnail': { body: {} }, 'GET /api/photos/62/thumbnail': { body: {} }, 'GET /api/photos/61/1568': { body: {} }, 'GET /api/photos/62/1568': { body: {} } });
  const inner = globalThis.fetch;
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
    seen.push({ url: String(input), authorization: new Headers(init?.headers).get('Authorization') });
    return inner(input, init);
  });
  let n = 0;
  URL.createObjectURL = vi.fn(() => {
    const url = 'blob:photo-' + n++;
    created.push(url);
    return url;
  });
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});
const show = (): Promise<HTMLElement> => mount(<Timeline params={{ id: '21' }} />);

describe('Timeline', () => {
  it('shows the photo strip, the status ribbon with words, and what happened, newest first', async () => {
    const page = await show();
    expect(page.querySelectorAll('.thumb')).toHaveLength(2);
    const ribbon = page.querySelector('.ribbon')?.textContent ?? '';
    expect(ribbon).toContain('Stressed');
    expect(ribbon).toContain('Healthy');
    const events = [...page.querySelectorAll('.events li')].map((li) => li.textContent ?? '');
    expect(events[0]).toContain('Stressed to Healthy');
    expect(events[1]).toContain('Watered · Anna');
    expect(events[2]).toContain('Healthy to Stressed: Yellow leaves');
  });

  it('loads every photo with the client: the header carries the credential, the URL and the page never do', async () => {
    const page = await show();
    const photos = seen.filter((s) => s.url.startsWith('/api/photos/'));
    expect(photos.map((p) => p.url).sort()).toEqual(['/api/photos/61/thumbnail', '/api/photos/62/thumbnail']);
    for (const p of photos) {
      expect(p.authorization).toMatch(/^tma /);
      expect(p.url).not.toMatch(/[?#]|tma|hash|auth/);
    }
    const sources = [...page.querySelectorAll('img')].map((i) => i.getAttribute('src'));
    expect(sources.every((s) => s?.startsWith('blob:'))).toBe(true);
    expect(page.innerHTML).not.toContain('/api/photos');
  });

  it('compares two photos with a slider, earlier one first, and leaves the blob URLs to be revoked', async () => {
    const page = await show();
    const [a, b] = [...page.querySelectorAll('.thumb')] as HTMLElement[];
    await click(b as HTMLElement); // pick the later one first: order still follows the date
    await click(a as HTMLElement);
    expect(page.textContent).toContain('Before: ');
    expect(page.querySelector('.compare input[type="range"]')).not.toBeNull();
    expect(seen.some((s) => s.url === '/api/photos/61/1568')).toBe(true);
    expect(seen.some((s) => s.url === '/api/photos/62/1568')).toBe(true);
    const labels = [...page.querySelectorAll('.thumb-label')].map((l) => l.textContent);
    expect(labels).toEqual(['Before', 'After']);
    unmountAll();
    expect(URL.revokeObjectURL).toHaveBeenCalled();
  });

  it('says when there are no photos, and when the history was cut', async () => {
    installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/plants/21/timeline': { body: { ...TIMELINE, items: [], truncated: true } } });
    const text = (await show()).textContent ?? '';
    expect(text).toContain('No photos yet');
    expect(text).toContain('No status changes recorded yet.');
    expect(text).toContain('Showing the newest 1000 entries.');
  });

  it('shows an error with a retry', async () => {
    installServer({ 'GET /api/plants/21/timeline': { status: 500, body: { error: 'internal' } } });
    expect((await show()).textContent).toContain('Try again');
  });
});
