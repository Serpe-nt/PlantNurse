import { act } from 'preact/test-utils';
import { render } from 'preact';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { heatmap, mount, spot, unmountAll } from '../../care/testing';
import { ADMIN, installServer, roomOut, type Answer } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { HeatmapScreen } from './HeatmapScreen';

const base = (over: Record<string, Answer> = {}): Record<string, Answer> => ({
  'GET /api/me': { body: ADMIN }, 'GET /api/rooms/3': { body: roomOut() }, 'GET /api/plants': { body: { plants: [] } }, 'GET /api/rooms/3/heatmap': { body: heatmap() }, ...over,
});
const tick = (ms: number): Promise<void> => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

beforeEach(() => {
  installWebApp(fakeWebApp());
  history.replaceState(null, '', '/app/rooms/3/heatmap');
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext;
});
afterEach(() => {
  vi.useRealTimers();
  unmountAll();
  vi.unstubAllGlobals();
});

describe('Q40 B060.outage.1: a failed room fetch', () => {
  it('says so with a retry, and never claims the room has no plan', async () => {
    let fail = true;
    installServer(base({ 'GET /api/rooms/3': () => (fail ? { status: 500, body: { error: 'internal' } } : { body: roomOut() }) }));
    const page = await mount(<HeatmapScreen params={{ id: '3' }} />);
    expect(page.textContent).not.toContain('room plan is not available');
    expect(page.querySelector('[role="alert"]')).not.toBeNull();
    const retry = [...page.querySelectorAll('button')].find((b) => b.textContent?.includes('Try again')) as HTMLButtonElement;
    expect(retry).toBeTruthy();
    fail = false;
    await act(() => retry.click());
    await act(() => new Promise<void>((r) => setTimeout(r, 0)));
    expect(page.querySelector('[role="alert"]')).toBeNull();
    expect(page.querySelector('canvas')).not.toBeNull();
  });
});

describe('Q40 M085.a11y.1: month slider', () => {
  it('announces the month name', async () => {
    installServer(base());
    const page = await mount(<HeatmapScreen params={{ id: '3' }} />);
    const slider = page.querySelector('input[type="range"]') as HTMLInputElement;
    await act(() => {
      slider.value = '3';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(slider.getAttribute('aria-valuetext')).toBe('March');
  });
});

describe('Q40 B060.mistakes.1: a picked spot belongs to its result', () => {
  it('forgets the pick when a fresh result replaces the stale one', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    let n = 0;
    const first = heatmap({ stale: true, spots: [spot({ spot_id: '0' }), spot({ spot_id: '1', kind: 'wall_band', height_m: 0.8, window_id: null, dli_level: Array.from({ length: 12 }, () => 2) })] });
    const second = heatmap({ spots: [spot({ spot_id: '0' }), spot({ spot_id: '1', kind: 'wall_band', height_m: 0.8, window_id: null, dli_level: Array.from({ length: 12 }, () => 11) })] });
    installServer(base({ 'GET /api/rooms/3/heatmap': () => ({ body: n++ === 0 ? first : second }) }));
    const host = document.createElement('div');
    await act(() => render(<HeatmapScreen params={{ id: '3' }} />, host));
    await tick(0);
    const rows = host.querySelectorAll('.spot-list button');
    await act(() => (rows[rows.length - 1] as HTMLButtonElement).click());
    expect(host.querySelector('.spot-detail')?.textContent).toContain('2 mol');
    await tick(2500);
    expect(host.textContent).not.toContain('A newer light map is being prepared');
    expect(host.querySelector('.spot-detail')).toBeNull(); // not another spot's numbers under the old pick
    render(null, host);
  });
});
