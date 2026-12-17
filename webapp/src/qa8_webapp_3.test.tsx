import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './api/client';
import { savePlacements, saveRoom } from './editor/api';
import { adoptIds, draftOf, type RoomDraft } from './editor/model';
import { saveEdits } from './editor/save';
import { ADMIN, HELPER, installServer, plantOut, roomOut, windowOut } from './editor/testing';
import type { RoomOut } from './editor/types';
import { setLanguage, tn } from './i18n';
import { RoomEditor } from './screens/room-editor/RoomEditor';
import { rainText } from './screens/dashboard/Dashboard';
import { describeSpot } from './screens/heatmap/describe';
import { fakeWebApp, installWebApp } from './shell/testing';

vi.mock('./editor/api', async (original) => ({
  ...(await original<typeof import('./editor/api')>()),
  saveRoom: vi.fn(),
  savePlacements: vi.fn(),
}));

let host: HTMLElement | null = null;
const tick = (): Promise<void> => act(() => new Promise((resolve) => setTimeout(resolve, 0)));
async function open(): Promise<void> {
  host = document.createElement('div');
  document.body.append(host);
  await act(() => render(<RoomEditor params={{ id: '3' }} />, host!));
  await tick();
  await tick();
  await tick();
}
async function unmount(): Promise<void> {
  if (!host) return;
  await act(() => render(null, host!));
  host.remove();
  host = null;
}
const draftKeys = (): string[] => Object.keys(localStorage).filter((k) => k.startsWith('pn_draft_'));

beforeEach(() => {
  localStorage.clear();
  installWebApp(fakeWebApp());
});
afterEach(async () => {
  await unmount();
  localStorage.clear();
  setLanguage('en');
});

describe('qa8 webapp batch 3', () => {
  it('B55: Ukrainian missing-facts note uses the genitive plural for 2-4', () => {
    setLanguage('uk');
    for (const n of [2, 3, 4]) expect(tn('home.missingFacts', n)).toContain('рослин');
    expect(tn('home.missingFacts', 2)).not.toContain('рослини');
  });

  it('A113: a trace of rain that rounds to 0.0 shows no rain clause', () => {
    expect(rainText(0.04)).toBe('');
    expect(rainText(0)).toBe('');
    expect(rainText(0.06)).toBe(', 0.1 mm rain');
  });

  it('A114: a wall-band spot line does not repeat the band name', () => {
    const legend = [0, 1, 2, 3].map((index) => ({ index, min_dli: index, max_dli: index + 1, label: 'L' + index, reaches: null }));
    const band: any = { spot_id: '1', kind: 'wall_band', x_m: 0, y_m: 0, height_m: 0.8, window_id: null, plant_id: null,
      dli_level: Array(12).fill(3.5), sun_hours: Array(12).fill(2), bins: Array(12).fill(3), suitable: null };
    const text = describeSpot(band, 6, { legend } as any, null, new Map(), null);
    expect(text.startsWith('Along the wall, canopy 0.8 m:')).toBe(true);
    expect(text.toLowerCase().split('along the wall').length).toBe(2);
    setLanguage('uk');
    expect(describeSpot(band, 6, { legend } as any, null, new Map(), null).toLowerCase().split('уздовж стіни').length).toBe(2);
  });

  it('B57: the window count heading takes the Ukrainian and English plural', async () => {
    setLanguage('uk');
    expect(tn('ed.windowsHeading', 1)).toBe('Вікно (1)');
    expect(tn('ed.windowsHeading', 3)).toBe('Вікна (3)');
    expect(tn('ed.windowsHeading', 5)).toBe('Вікон (5)');
    setLanguage('en');
    installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/rooms/3': { body: { ...roomOut(), windows: [windowOut({ window_id: 1 })] } } });
    await open();
    expect([...host!.querySelectorAll('h2')].map((h) => h.textContent)).toContain('Window (1)');
  });

  it('B56: opening a room as a member who cannot edit keeps an unsaved admin draft', async () => {
    installServer({ 'GET /api/me': { body: { ...ADMIN, member: HELPER.member } }, 'GET /api/rooms/3': { body: roomOut() } });
    await open();
    const roomBtn = [...host!.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'Room…') as HTMLButtonElement;
    await act(() => roomBtn.click());
    await tick();
    const input = document.querySelector<HTMLInputElement>('[role="dialog"] input:not([type]), [role="dialog"] input[type="text"]')!;
    await act(() => {
      input.value = 'Kitchen unsaved';
      input.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await tick();
    await unmount();
    const before = draftKeys();
    expect(before.length).toBeGreaterThan(0);
    installServer({ 'GET /api/me': { body: HELPER }, 'GET /api/rooms/3': { body: roomOut() } });
    await open();
    expect(draftKeys()).toEqual(before);
  });

  it('A115: after a partly done save the new window keeps the id the server gave it', async () => {
    const base = roomOut({ revision: 3, windows: [], plants: [plantOut(5, 'Fern', { x_m: 1, y_m: 1 })] });
    const created = roomOut({ revision: 4, windows: [windowOut({ window_id: 21 })], plants: base.plants });
    vi.mocked(saveRoom).mockResolvedValue(created);
    vi.mocked(savePlacements).mockRejectedValueOnce(new ApiError('network', 'net', 0));
    let draft: RoomDraft = draftOf(base);
    draft.windows = [{ ...draftOf(created).windows[0]!, key: 'new1', window_id: null }];
    draft.plants[0]!.x_m = 2;
    let latest: RoomOut = base;
    await expect(saveEdits(draft, base, (r) => (latest = r))).rejects.toThrow();
    draft = adoptIds(draft, latest);
    expect(draft.windows[0]!.window_id).toBe(21);
    vi.mocked(saveRoom).mockClear();
    vi.mocked(savePlacements).mockResolvedValue(created);
    await saveEdits(draft, latest, (r) => (latest = r));
    expect(saveRoom).not.toHaveBeenCalled(); // geometry already saved; no second save replaces the window
  });

  it('A115 (screen): Save again after the placements step failed does not re-send the new window without its id', async () => {
    const plants = [plantOut(21, 'Monstera', { x_m: 1, y_m: 1 }), plantOut(22, 'Orchid', { x_m: 3, y_m: 2 })];
    installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/rooms/3': { body: roomOut({ plants }) } });
    // the server echoes the saved room, giving the new window id 21
    vi.mocked(saveRoom).mockReset();
    vi.mocked(savePlacements).mockReset();
    vi.mocked(saveRoom).mockImplementation(async () =>
      roomOut({ revision: 3, windows: [windowOut(), windowOut({ window_id: 21, wall: 'A', offset_m: 0, height_m: 1.2, sill_m: 0.9 })], plants }),
    );
    vi.mocked(savePlacements).mockRejectedValueOnce(new ApiError('network', 'net', 0));
    vi.mocked(savePlacements).mockImplementation(async () => roomOut({ revision: 4, plants }));
    await open();
    const button = (label: string): HTMLButtonElement =>
      [...host!.querySelectorAll('button')].find((b) => b.textContent?.trim() === label) as HTMLButtonElement;
    const press = async (el: HTMLElement): Promise<void> => {
      await act(() => el.click());
      await tick();
    };
    await press(button('Add window'));
    await press(button('A · N 0°'));
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    const screenOf = (x: number, y: number): [number, number] => [52 + x * 51.2, 52 + (4 - y) * 51.2];
    const hit = host!.querySelector('[data-hit="plant"][data-key="22"]') as Element;
    for (const [type, [clientX, clientY]] of [['pointerdown', screenOf(3, 2)], ['pointermove', screenOf(3.5, 2)], ['pointerup', screenOf(3.5, 2)]] as const)
      await act(() => {
        hit.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX, clientY, pointerId: 1, buttons: type === 'pointerup' ? 0 : 1 }));
      });
    await tick();
    await press(button('Save')); // room saved, placements fail
    expect(saveRoom).toHaveBeenCalledTimes(1);
    expect(savePlacements).toHaveBeenCalledTimes(1);
    await press(button('Save'));
    expect(savePlacements).toHaveBeenCalledTimes(2);
    expect(saveRoom).toHaveBeenCalledTimes(1); // old code sent the window with window_id null again, replacing it
  });
});
