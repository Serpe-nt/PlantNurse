import { render } from 'preact';
import { useState } from 'preact/hooks';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { anna, click, mount, unmountAll } from '../../care/testing';
import type { TimelineOut } from '../../care/types';
import { ADMIN, installServer } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { Sheet } from '../../ui/Sheet';
import { Timeline } from './Timeline';

const photo = (id: number, at: string) => ({ type: 'photo' as const, happened_at: at, attachment_id: id, source: 'chat', view_type: 'whole_plant', uploader: anna });
const care = (id: number, at: string, approximate: boolean) => ({
  type: 'care' as const, happened_at: at,
  entry: { record: { kind: 'care' as const, id, recorded_at: at, undo_until: null }, kind: 'water' as const, happened_at: at, approximate, origin: approximate ? 'intake' : 'app', member: anna, recorded_by: anna, occurrence_id: null, amount_ml: null, strength: null, check_result: null },
});
const DETAIL = { facts: { plant: { plant_id: 21, nickname: 'Fern', status: 'stressed' } } };

function serve(timeline: TimelineOut, extra: Record<string, { body: unknown }> = {}): void {
  installWebApp(fakeWebApp());
  installServer({
    'GET /api/me': { body: ADMIN }, 'GET /api/plants/21/timeline': { body: timeline },
    'GET /api/photos/61/thumbnail': { body: {} }, 'GET /api/photos/62/thumbnail': { body: {} }, ...extra,
  } as Parameters<typeof installServer>[0]);
  let n = 0;
  URL.createObjectURL = vi.fn(() => 'blob:photo-' + n++);
  URL.revokeObjectURL = vi.fn();
}
beforeEach(() => installWebApp(fakeWebApp()));
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

describe('qa8 timeline', () => {
  it('shows the current status on the ribbon when the truncated window holds no status change', async () => {
    serve({ plant_id: 21, truncated: true, items: [care(1, '2026-11-03T09:00:00Z', false)] }, { 'GET /api/plants/21': { body: DETAIL } });
    const page = await mount(<Timeline params={{ id: '21' }} />);
    expect(page.querySelector('.ribbon')?.textContent).toContain('Stressed');
  });

  it('labels an approximate reported watering as reported: day only, no member', async () => {
    serve({ plant_id: 21, truncated: false, items: [care(3, '2026-11-03T09:00:00Z', true)] });
    const page = await mount(<Timeline params={{ id: '21' }} />);
    const text = page.querySelector('.events li')?.textContent ?? '';
    expect(text).toMatch(/around .*\(reported\)/);
    expect(text).not.toContain('Anna');
    expect(text).not.toMatch(/\d:\d\d/);
  });

  it('does not label a lone picked photo; labels both once two are picked', async () => {
    serve({ plant_id: 21, truncated: false, items: [photo(61, '2026-10-02T09:00:00Z'), photo(62, '2026-11-02T09:00:00Z')] });
    const page = await mount(<Timeline params={{ id: '21' }} />);
    const thumbs = [...page.querySelectorAll('.thumb')] as HTMLElement[];
    click(thumbs[1]!);
    expect([...page.querySelectorAll('.thumb-label')]).toHaveLength(0);
    click(thumbs[0]!);
    expect([...page.querySelectorAll('.thumb-label')].map((l) => l.textContent)).toEqual(['Before', 'After']);
  });
});

describe('qa8 sheet focus', () => {
  it('keeps focus in a field while the parent re-renders with an inline onClose', () => {
    function Parent() {
      const [name, setName] = useState('');
      return (
        <Sheet open title="Room" onClose={() => setName('')}>
          <input id="name" value={name} onInput={(e) => setName(e.currentTarget.value)} />
        </Sheet>
      );
    }
    const host = document.createElement('div');
    document.body.appendChild(host);
    render(<Parent />, host);
    const input = host.querySelector('#name') as HTMLInputElement;
    input.focus();
    act(() => {
      input.value = 'K';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(document.activeElement).toBe(input);
    render(null, host);
  });
});
