import { act } from 'preact/test-utils';
import { render } from 'preact';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { button, click, heatmap, LEGEND, mount, spot, unmountAll } from '../../care/testing';
import { COPERNICUS } from '../../charts/Attribution';
import { ADMIN, installServer, roomOut, type Answer } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { HeatmapScreen } from './HeatmapScreen';

const PLANTS = { plants: [{ plant: { plant_id: 21, nickname: 'Fern', status: 'healthy' }, species_name: 'Boston fern', room_id: 3, room_name: 'Living room', outdoor: false }, { plant: { plant_id: 31, nickname: 'Basil', status: 'healthy' }, species_name: null, room_id: 5, room_name: 'Balcony', outdoor: true }] };
const base = (over: Record<string, Answer> = {}): Record<string, Answer> => ({
  'GET /api/me': { body: ADMIN }, 'GET /api/rooms/3': { body: roomOut() }, 'GET /api/plants': { body: PLANTS }, 'GET /api/rooms/3/heatmap': { body: heatmap() }, ...over,
});
const show = (): Promise<HTMLElement> => mount(<HeatmapScreen params={{ id: '3' }} />);
const spotLines = (page: HTMLElement): string[] => [...page.querySelectorAll('.spot-list button')].map((b) => b.textContent ?? '');

beforeEach(() => {
  installWebApp(fakeWebApp());
  history.replaceState(null, '', '/app/rooms/3/heatmap');
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext; // jsdom has no canvas
});
afterEach(() => {
  vi.useRealTimers();
  unmountAll();
  vi.unstubAllGlobals();
});

describe('the light map screen', () => {
  it('shows the legend with its words, the shapes key, the modelled-estimate note and the Copernicus line', async () => {
    installServer(base());
    const page = await show();
    for (const bin of LEGEND) expect(page.querySelector('.legend')?.textContent).toContain(bin.label);
    expect(page.querySelectorAll('.legend .swatch')).toHaveLength(6); // number and hatching, not just colour
    expect(page.textContent).toContain('Modelled estimates');
    expect(page.textContent).toContain(COPERNICUS);
    expect(page.querySelector('canvas')?.getAttribute('aria-label')).toContain('Living room');
  });

  it('always lists sill spots as "on the sill"; the height selector filters wall-band and plant spots only', async () => {
    installServer(base());
    const page = await show();
    const sills = (): number => spotLines(page).filter((l) => l.startsWith('On the sill')).length;
    expect(page.querySelector('summary')?.textContent).toBe('All 2 spots in words'); // 0.8 m: the sill and one wall spot
    expect(sills()).toBe(1);
    for (const [height, others] of [['0.3 m', 'Along the wall, canopy 0.3 m'], ['1.2 m', 'Where Fern stands, canopy 1.2 m'], ['0.8 m', 'Along the wall, canopy 0.8 m']] as const) {
      await click(button(page, height));
      expect(sills()).toBe(1);
      expect(spotLines(page).some((l) => l.startsWith(others))).toBe(true);
      expect(spotLines(page)).toHaveLength(2);
    }
    expect(spotLines(page)[0]).toContain('window on wall B · E 90°'); // the window's wall and facing, via frame.ts
  });

  it('follows the month slider', async () => {
    const dli = Array.from({ length: 12 }, (_, i) => i + 1);
    installServer(base({ 'GET /api/rooms/3/heatmap': { body: heatmap({ spots: [spot({ dli_level: dli })] }) } }));
    const page = await show();
    expect(spotLines(page)[0]).toContain('12 mol/m²/day'); // December, from the household's today
    const slider = page.querySelector('input[type="range"]') as HTMLInputElement;
    await act(() => {
      slider.value = '3';
      slider.dispatchEvent(new Event('input', { bubbles: true }));
    });
    expect(spotLines(page)[0]).toContain('3 mol/m²/day');
    expect(page.textContent).toContain('Month: March');
  });

  it('asks for the picked plant and uses only the server\'s "suitable"', async () => {
    history.replaceState(null, '', '/app/rooms/3/heatmap?plant=21');
    const spots = [
      spot({ spot_id: '0', suitable: true, dli_level: Array.from({ length: 12 }, () => 8) }),
      spot({ spot_id: '1', kind: 'wall_band', height_m: 0.8, suitable: false, dli_level: Array.from({ length: 12 }, () => 14) }), // bright, but not suitable
    ];
    const { calls } = installServer(base({ 'GET /api/rooms/3/heatmap?plant_id=21': { body: heatmap({ spots, selected_plant_id: 21, selection: 'ready', selected_plant_position: { x_m: 1, y_m: 1, height_m: 0.4 } }) } }));
    const page = await show();
    expect(calls.some((c) => c.path === '/api/rooms/3/heatmap?plant_id=21')).toBe(true);
    const lines = spotLines(page);
    expect(lines.find((l) => l.startsWith('On the sill'))).toContain('Suits Fern');
    expect(lines.find((l) => l.startsWith('Along the wall'))).toContain('Does not suit Fern');
    expect((page.querySelector('select') as HTMLSelectElement).value).toBe('21');
    expect(page.querySelectorAll('option')).toHaveLength(2); // no plant, and Fern; the outdoor Basil is not offered
  });

  it('says so when the species is unknown, and when a newer map is being prepared', async () => {
    history.replaceState(null, '', '/app/rooms/3/heatmap?plant=21');
    installServer(base({ 'GET /api/rooms/3/heatmap?plant_id=21': { body: heatmap({ stale: true, selection: 'species_unknown', selected_plant_id: 21 }) } }));
    const text = (await show()).textContent ?? '';
    expect(text).toContain('species of Fern is unknown');
    expect(text).toContain('A newer light map is being prepared');
  });

  it('shows why there is no map, and refuses an outdoor room politely', async () => {
    installServer(base({ 'GET /api/rooms/3/heatmap': { body: { state: 'not_available', reason: 'no_location' } } }));
    expect((await show()).textContent).toContain('The household location is not set yet.');
    unmountAll();
    installServer(base({ 'GET /api/rooms/3/heatmap': { status: 422, body: { error: 'validation_failed', field: 'room_id', reason: 'outdoor' } } }));
    expect((await show()).textContent).toContain('Light maps are for indoor rooms.');
  });
});

describe('while the light map is prepared', () => {
  async function tick(ms: number): Promise<void> {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(ms);
      for (let round = 0; round < 3; round++) {
        for (let i = 0; i < 10; i++) await new Promise<void>((resolve) => setImmediate(resolve));
        await vi.advanceTimersByTimeAsync(0); // renders are deferred with a (fake) timer
      }
    });
  }

  it('shows the preparing state, asks again after 2 s, 5 s, then every 15 s, stops after 5 minutes, and retries on request', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    let ready = false;
    const { calls } = installServer(base({ 'GET /api/rooms/3/heatmap': () => (ready ? { body: heatmap() } : { status: 202, body: { state: 'preparing', reason: null } }) }));
    const host = document.createElement('div');
    await act(() => render(<HeatmapScreen params={{ id: '3' }} />, host));
    await tick(0);
    const asks = (): number => calls.filter((c) => c.path === '/api/rooms/3/heatmap').length;
    expect(host.textContent).toContain('Light map is being prepared');
    expect(host.textContent).toContain(COPERNICUS);
    expect(asks()).toBe(1);
    await tick(1999);
    expect(asks()).toBe(1);
    await tick(1);
    expect(asks()).toBe(2); // 2 s
    await tick(4999);
    expect(asks()).toBe(2);
    await tick(1);
    expect(asks()).toBe(3); // then 5 s
    await tick(14_999);
    expect(asks()).toBe(3);
    await tick(1);
    expect(asks()).toBe(4); // then every 15 s
    await tick(5 * 60_000);
    expect(host.textContent).toContain('taking longer than expected');
    const before = asks();
    await tick(60_000);
    expect(asks()).toBe(before); // stopped
    ready = true;
    await act(() => (host.querySelector('.state .button') as HTMLButtonElement).click());
    await tick(0);
    expect(asks()).toBe(before + 1);
    expect(host.textContent).toContain('Modelled estimates'); // the map arrived
    render(null, host);
  });

  it('keeps a stale map on screen and only stops asking at the 5-minute limit', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    const { calls } = installServer(base({ 'GET /api/rooms/3/heatmap': { body: heatmap({ stale: true }) } }));
    const host = document.createElement('div');
    await act(() => render(<HeatmapScreen params={{ id: '3' }} />, host));
    await tick(0);
    const asks = (): number => calls.filter((c) => c.path === '/api/rooms/3/heatmap').length;
    expect(host.textContent).toContain('A newer light map is being prepared');
    expect(asks()).toBe(1);
    await tick(2000);
    expect(asks()).toBe(2); // it does keep asking while it can
    await tick(5 * 60_000 + 20_000);
    const stopped = asks();
    expect(host.textContent).not.toContain('taking longer than expected');
    expect(host.querySelector('.legend')).not.toBeNull(); // the map the user was looking at is still there
    expect(host.textContent).toContain('A newer light map is being prepared');
    await tick(60_000);
    expect(asks()).toBe(stopped);
    render(null, host);
  });

  it('turns into the map as soon as an answer is ready', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'Date'] });
    let n = 0;
    installServer(base({ 'GET /api/rooms/3/heatmap': () => (n++ === 0 ? { status: 202, body: { state: 'preparing', reason: null } } : { body: heatmap() }) }));
    const host = document.createElement('div');
    await act(() => render(<HeatmapScreen params={{ id: '3' }} />, host));
    await tick(0);
    expect(host.textContent).toContain('Light map is being prepared');
    await tick(2000);
    expect(host.textContent).not.toContain('Light map is being prepared');
    expect(host.querySelector('.legend')).not.toBeNull();
    render(null, host);
  });
});
