import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ADMIN, HELPER, installServer, plantOut, roomOut, windowOut, type Call } from '../../editor/testing';
import type { PlacementIn, RoomOut, RoomSaveIn } from '../../editor/types';
import { routes, type Route } from '../../routes';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { RoomEditor } from './RoomEditor';

let host: HTMLElement;
const tick = (): Promise<void> => act(() => new Promise((resolve) => setTimeout(resolve, 0)));

async function open(): Promise<HTMLElement> {
  host = document.createElement('div');
  document.body.append(host);
  await act(() => render(<RoomEditor params={{ id: '3' }} />, host));
  await tick();
  await tick();
  return host;
}
async function unmount(): Promise<void> {
  await act(() => render(null, host));
  host.remove();
}
const button = (label: string): HTMLButtonElement => {
  const found = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === label);
  if (!found) throw new Error(`no button "${label}" in: ${host.textContent}`);
  return found;
};
const hasButton = (label: string): boolean => [...host.querySelectorAll('button')].some((b) => b.textContent?.trim() === label);
const press = async (el: HTMLElement): Promise<void> => {
  await act(() => el.click());
  await tick();
};
const type = async (label: string, value: string): Promise<void> => {
  const input = [...document.querySelectorAll('label.field')].find((l) => l.textContent?.includes(label))?.querySelector('input');
  if (!input) throw new Error(`no field "${label}"`);
  await act(() => {
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
};
const row = (text: string): HTMLElement => {
  const found = [...host.querySelectorAll<HTMLElement>('.row')].find((r) => r.textContent?.includes(text));
  if (!found) throw new Error(`no row "${text}"`);
  return found;
};

/** The canvas is 360 px wide in jsdom (no layout), so a 5 x 4 m room is drawn at 51.2 px/m with a 52 px margin. */
const screenOf = (x: number, y: number): [number, number] => [52 + x * 51.2, 52 + (4 - y) * 51.2];
async function pointer(type: string, [clientX, clientY]: [number, number], target: Element, pointerId = 1): Promise<void> {
  await act(() => {
    target.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX, clientY, pointerId, buttons: type === 'pointerup' ? 0 : 1 }));
  });
}
const svg = (): SVGSVGElement => host.querySelector('svg.canvas') as SVGSVGElement;
const monsteraHit = (): Element => host.querySelector('[data-hit="plant"][data-key="21"]') as Element;

const saved = (over: Partial<RoomOut> = {}): RoomOut => roomOut({ revision: 3, ...over });
let server: ReturnType<typeof installServer>;
const callsTo = (method: string, path: string): Call[] => server.calls.filter((c) => c.method === method && c.path === path);

function answer(me = ADMIN, extra: Parameters<typeof installServer>[0] = {}): void {
  server = installServer({
    'GET /api/me': { body: me },
    'GET /api/rooms/3': { body: roomOut() },
    ...extra,
  });
}

beforeEach(() => {
  localStorage.clear();
});
afterEach(async () => {
  await unmount();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('the light map link', () => {
  const saved = [...routes];
  const heatmap: Route = { path: '/rooms/:id/heatmap', component: () => null };
  // The registry is replaced, not read from the tree: with the route it is registered, without it it is not.
  const registry = (...list: Route[]): void => {
    routes.splice(0, routes.length, ...list);
  };
  const lightMap = (): HTMLAnchorElement | undefined =>
    [...host.querySelectorAll<HTMLAnchorElement>('a.row')].find((a) => a.textContent?.includes('Light map'));
  afterEach(() => registry(...saved));

  it('is a row-sized link to the room light map of an indoor room when the route exists', async () => {
    registry(heatmap);
    installWebApp(fakeWebApp());
    answer();
    await open();
    expect(lightMap()?.getAttribute('href')).toMatch(/\/rooms\/3\/heatmap$/);
    expect(lightMap()?.classList.contains('row')).toBe(true); // the list row that carries the 44 px tap target
  });

  it('is also there for a helper, who can read the room', async () => {
    registry(heatmap);
    installWebApp(fakeWebApp());
    answer(HELPER);
    await open();
    expect(lightMap()).toBeDefined();
  });

  it('is absent for an outdoor room', async () => {
    registry(heatmap);
    installWebApp(fakeWebApp());
    answer(ADMIN, { 'GET /api/rooms/3': { body: roomOut({ kind: 'outdoor', slab_above: false, railing: 'none' }) } });
    await open();
    expect(lightMap()).toBeUndefined();
  });

  it('is absent when the route is not registered', async () => {
    registry();
    installWebApp(fakeWebApp());
    answer();
    await open();
    expect(lightMap()).toBeUndefined();
  });
});

describe('vertical swipes', () => {
  it('are disabled on entering the editor and enabled again on leaving', async () => {
    const disable = vi.fn();
    const enable = vi.fn();
    installWebApp(fakeWebApp({ disableVerticalSwipes: disable, enableVerticalSwipes: enable }));
    answer();
    await open();
    expect(disable).toHaveBeenCalledOnce();
    expect(enable).not.toHaveBeenCalled();
    await act(() => render(null, host));
    expect(enable).toHaveBeenCalledOnce();
  });
});

describe('roles', () => {
  it('shows an admin the editing controls', async () => {
    installWebApp(fakeWebApp());
    answer();
    await open();
    for (const label of ['Undo', 'Add window', 'Room…', 'Save']) expect(hasButton(label)).toBe(true);
    expect(host.querySelectorAll('[data-hit]').length).toBe(3); // the window and two plants
  });

  it('gives a helper a read-only view with every editing control absent', async () => {
    const disable = vi.fn();
    installWebApp(fakeWebApp({ disableVerticalSwipes: disable }));
    answer(HELPER);
    await open();
    for (const label of ['Undo', 'Add window', 'Room…', 'Save']) expect(hasButton(label)).toBe(false);
    expect(host.querySelectorAll('[data-hit]').length).toBe(0);
    expect(host.textContent).toContain('View only');
    expect(host.textContent).toContain('Window B · E 90°'); // the data is still all there
    await press(row('Monstera'));
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(disable).toHaveBeenCalled(); // pan and pinch still need the swipes off
  });
});

describe('dragging and saving a plant', () => {
  it('snaps the drag to 5 cm, then saves the placement with the new position', async () => {
    installWebApp(fakeWebApp());
    answer(ADMIN, { 'PUT /api/rooms/3/placements': { body: saved() } });
    await open();
    await pointer('pointerdown', screenOf(1, 1), monsteraHit());
    await pointer('pointermove', screenOf(2.03, 2.97), monsteraHit());
    expect(row('Monstera').textContent).toContain('x 2.05 m, y 2.95 m');
    await pointer('pointerup', screenOf(2.03, 2.97), monsteraHit());
    await tick();
    expect(button('Undo').disabled).toBe(false);
    await press(button('Save'));
    const put = callsTo('PUT', '/api/rooms/3/placements');
    expect(put).toHaveLength(1);
    const entries = (put[0]?.body as { placements: PlacementIn[] }).placements;
    expect(entries).toEqual([
      { plant_id: 21, x_m: 2.05, y_m: 2.95, height_preset: null, canopy_height_m: null, canopy_width_m: null },
    ]); // only the plant that moved; no height and no width value, since the member changed neither
    expect(callsTo('PUT', '/api/rooms/3')).toHaveLength(0); // the room itself did not change
  });

  it('a moved default estimate is sent without a height, so it stays an estimate', async () => {
    installWebApp(fakeWebApp());
    const fig = plantOut(21, 'Monstera', { height_preset: 'table', canopy_height_m: 0.8, height_source: 'default', height_is_estimate: true });
    answer(ADMIN, { 'GET /api/rooms/3': { body: roomOut({ plants: [fig] }) }, 'PUT /api/rooms/3/placements': { body: saved() } });
    await open();
    expect(row('Monstera').textContent).toContain('height about 0.8 m, estimated');
    await pointer('pointerdown', screenOf(1, 1), monsteraHit());
    await pointer('pointermove', screenOf(2, 2), monsteraHit());
    await pointer('pointerup', screenOf(2, 2), monsteraHit());
    await tick();
    await press(button('Save'));
    const entries = (callsTo('PUT', '/api/rooms/3/placements')[0]?.body as { placements: PlacementIn[] }).placements;
    expect(entries[0]).toMatchObject({ plant_id: 21, height_preset: null, canopy_height_m: null });
  });

  it('sends the preset the member picked, and the plant line stops showing the old number until it is saved', async () => {
    installWebApp(fakeWebApp());
    const fig = plantOut(21, 'Monstera', { height_preset: 'table', canopy_height_m: 0.8, height_source: 'default', height_is_estimate: true });
    answer(ADMIN, { 'GET /api/rooms/3': { body: roomOut({ plants: [fig] }) }, 'PUT /api/rooms/3/placements': { body: saved() } });
    await open();
    await press(row('Monstera'));
    await press([...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')].find((b) => b.textContent?.trim() === 'Shelf') as HTMLElement);
    await press(document.querySelector('[role="dialog"] [aria-label="Close"]') as HTMLElement);
    expect(row('Monstera').textContent).toContain('height shelf, set from the preset when you save');
    expect(row('Monstera').textContent).not.toContain('0.8');
    await press(button('Save'));
    const entries = (callsTo('PUT', '/api/rooms/3/placements')[0]?.body as { placements: PlacementIn[] }).placements;
    expect(entries).toEqual([{ plant_id: 21, x_m: 1, y_m: 1, height_preset: 'shelf', canopy_height_m: null, canopy_width_m: null }]);
  });

  it('keeps a dragged plant on the floor and undoes the move', async () => {
    installWebApp(fakeWebApp());
    answer();
    await open();
    await pointer('pointerdown', screenOf(1, 1), monsteraHit());
    await pointer('pointermove', screenOf(9, -3), monsteraHit());
    await pointer('pointerup', screenOf(9, -3), monsteraHit());
    await tick();
    expect(row('Monstera').textContent).toContain('x 5 m, y 0 m');
    await press(button('Undo'));
    expect(row('Monstera').textContent).toContain('x 1 m, y 1 m');
  });

  it('a tap without movement opens the plant sheet instead of moving it', async () => {
    installWebApp(fakeWebApp());
    answer();
    await open();
    await pointer('pointerdown', screenOf(1, 1), monsteraHit());
    await pointer('pointerup', screenOf(1, 1), monsteraHit());
    await tick();
    expect(document.querySelector('[role="dialog"]')?.getAttribute('aria-label')).toBe('Monstera');
  });
});

describe('pinch', () => {
  it('two fingers scale and pan the drawing', async () => {
    installWebApp(fakeWebApp());
    answer();
    await open();
    const group = (): string => svg().querySelector('g')?.getAttribute('transform') ?? '';
    expect(group()).toBe('translate(0 0) scale(1)');
    await pointer('pointerdown', [100, 100], svg(), 1);
    await pointer('pointerdown', [200, 100], svg(), 2);
    await pointer('pointermove', [50, 100], svg(), 1);
    await pointer('pointermove', [250, 100], svg(), 2);
    await tick();
    expect(group()).toMatch(/scale\(2\)$/);
    await pointer('pointerup', [50, 100], svg(), 1);
    await pointer('pointerup', [250, 100], svg(), 2);
  });
});

describe('editing a window by number', () => {
  it('opens from the list, takes a typed offset, enforces the wall and saves it', async () => {
    installWebApp(fakeWebApp());
    answer(ADMIN, { 'PUT /api/rooms/3': { body: saved() } });
    await open();
    await press(row('Window B'));
    expect(document.querySelector('[role="dialog"]')).not.toBeNull();
    expect(document.body.textContent).toContain('Glass share of the opening (default 0.75)');
    await type('Offset', '3.5'); // wall B is 4 m long, the window 1 m wide
    expect(document.body.textContent).toContain('Window 1, offset runs past the end of its wall.');
    expect((button('Save') as HTMLButtonElement).disabled).toBe(true);
    await type('Offset', '2.25');
    expect(document.body.textContent).not.toContain('runs past');
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await press(button('Save'));
    const body = callsTo('PUT', '/api/rooms/3')[0]?.body as RoomSaveIn;
    expect(body.expected_revision).toBe(2);
    expect(body.room.windows[0]).toMatchObject({ window_id: 11, wall: 'B', offset_m: 2.25, glazed_fraction: 0.75, obstruction: { preset: 'open_sky' } });
  });
});

describe('unsaved drafts', () => {
  async function editAndClose(): Promise<void> {
    await open();
    await press(button('Room…'));
    await type('Name', 'Lounge');
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await unmount();
  }

  it('writes a draft on every change and offers to restore it after the app is reopened', async () => {
    installWebApp(fakeWebApp());
    answer();
    await editAndClose();
    expect(Object.keys(localStorage).sort()).toEqual(['pn_draft_7_3_2', 'pn_draft_7_3_index']);
    await open(); // the session was closed; the same server revision
    expect(host.textContent).toContain('Restore unsaved changes from');
    expect(host.textContent).not.toContain('changed on the server');
    expect(host.querySelector('h1')?.textContent).toBe('Living room'); // nothing applied yet
    await press(button('Restore'));
    expect(host.querySelector('h1')?.textContent).toBe('Lounge');
    expect(button('Undo').disabled).toBe(false); // the restored edit is one undo step from the server's room
  });

  it('says so when the server revision has moved on', async () => {
    installWebApp(fakeWebApp());
    answer();
    await editAndClose();
    answer(ADMIN, { 'GET /api/rooms/3': { body: roomOut({ revision: 5, name: 'Salon' }) } });
    await open();
    expect(host.textContent).toContain('changed on the server');
    expect(host.textContent).toContain('revision 2, now 5');
    await press(button('Restore anyway'));
    expect(host.querySelector('h1')?.textContent).toBe('Lounge');
  });

  it('discarding removes the draft', async () => {
    installWebApp(fakeWebApp());
    answer();
    await editAndClose();
    await open();
    await press(button('Discard'));
    expect(localStorage.length).toBe(0);
    expect(host.querySelector('.banner')).toBeNull();
  });

  it('does not overwrite the stored draft while the restore question is open', async () => {
    installWebApp(fakeWebApp());
    answer();
    await editAndClose();
    const before = localStorage.getItem('pn_draft_7_3_2');
    await open();
    expect(localStorage.getItem('pn_draft_7_3_2')).toBe(before);
  });

  it('keeps the draft when the save gets a 401, and clears it when a save succeeds', async () => {
    installWebApp(fakeWebApp());
    let status = 401;
    answer(ADMIN, {
      'PUT /api/rooms/3': () => (status === 401 ? { status, body: { error: 'unauthenticated', reason: 'expired' } } : { body: saved({ name: 'Lounge' }) }),
    });
    await open();
    await press(button('Room…'));
    await type('Name', 'Lounge');
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await press(button('Save'));
    expect(host.textContent).toContain('This session has expired. Close the app and open it again from the chat.');
    expect(localStorage.getItem('pn_draft_7_3_2')).not.toBeNull();
    expect(host.querySelector('h1')?.textContent).toBe('Lounge'); // the edits are still on screen
    status = 200;
    await press(button('Save'));
    expect(host.textContent).toContain('Saved.');
    expect(localStorage.length).toBe(0);
  });

  it('survives localStorage throwing', async () => {
    installWebApp(fakeWebApp());
    answer();
    const broken = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('full', 'QuotaExceededError');
    });
    await open();
    await press(button('Room…'));
    await type('Name', 'Lounge');
    expect(document.body.textContent).toContain('Lounge');
    broken.mockRestore();
  });
});

describe('a stale screen', () => {
  it('shows the conflict and lets the person keep their edits on the current room', async () => {
    installWebApp(fakeWebApp());
    const current = roomOut({ revision: 6, windows: [windowOut({ window_id: 12, offset_m: 3 })] });
    answer(ADMIN, {
      'PUT /api/rooms/3': { status: 409, body: { error: 'conflict', reason: 'room_revision', current } },
    });
    await open();
    await press(button('Room…'));
    await type('Name', 'Lounge');
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await press(button('Save'));
    expect(host.textContent).toContain('This room is now at revision 6');
    await press(button('Keep my edits on top'));
    expect(host.querySelector('h1')?.textContent).toBe('Lounge');
    expect(host.textContent).not.toContain('This room is now at revision');
    // the window the other person replaced is not mine to reuse: it is saved as a new one
    server.calls.length = 0;
    await press(button('Save'));
    const retry = callsTo('PUT', '/api/rooms/3')[0]?.body as RoomSaveIn;
    expect(retry.expected_revision).toBe(6);
    expect(retry.room.windows[0]?.window_id).toBeNull(); // window 11 is gone on the server: this one is new
    expect(retry.room.windows[1]?.window_id).toBe(12); // the other person's window stays: a save deletes what it omits
  });
});

describe('adding a window and saving a smaller room', () => {
  it('adds a window with the contract defaults on the chosen wall', async () => {
    installWebApp(fakeWebApp());
    answer(ADMIN, { 'PUT /api/rooms/3': { body: saved() } });
    await open();
    await press(button('Add window'));
    await press(button('A · N 0°'));
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await press(button('Save'));
    const windows = (callsTo('PUT', '/api/rooms/3')[0]?.body as RoomSaveIn).room.windows;
    expect(windows).toHaveLength(2);
    expect(windows[1]).toMatchObject({
      window_id: null,
      wall: 'A',
      offset_m: 0,
      width_m: 1,
      reveal_depth_m: 0.2,
      glazing: 'double',
      glazed_fraction: 0.75,
      opens_for_airing: false,
      obstruction: { preset: 'open_sky' },
      overhang_depth_m: null,
    });
  });

  it('saves the placements before the room when the room gets smaller', async () => {
    installWebApp(fakeWebApp());
    answer(ADMIN, {
      'PUT /api/rooms/3/placements': { body: roomOut({ plants: [plantOut(21, 'Monstera', { x_m: 1, y_m: 1 }), plantOut(22, 'Orchid', { x_m: 3.5, y_m: 2 })] }) },
      'PUT /api/rooms/3': { body: saved({ width_m: 4 }) },
    });
    await open();
    await pointer('pointerdown', screenOf(3, 2), host.querySelector('[data-hit="plant"][data-key="22"]') as Element);
    await pointer('pointermove', screenOf(3.5, 2), host.querySelector('[data-hit="plant"][data-key="22"]') as Element);
    await pointer('pointerup', screenOf(3.5, 2), host.querySelector('[data-hit="plant"][data-key="22"]') as Element);
    await tick();
    await press(button('Room…'));
    await type('Width', '4');
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await press(button('Save'));
    expect(server.calls.filter((c) => c.method === 'PUT').map((c) => c.path)).toEqual(['/api/rooms/3/placements', '/api/rooms/3']);
  });
});

describe('edits while a save is in flight', () => {
  it('are refused, so the save result cannot silently replace them', async () => {
    installWebApp(fakeWebApp());
    answer(ADMIN, { 'PUT /api/rooms/3': { body: saved() } });
    const inner = fetch;
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => (init?.method === 'PUT' ? gate.then(() => inner(input, init)) : inner(input, init)));
    await open();
    await press(row('Window B'));
    await type('Offset', '2.25');
    await press(document.querySelector('[aria-label="Close"]') as HTMLElement);
    await press(button('Save')); // the PUT now waits at the gate
    expect(hasButton('Saving…')).toBe(true);
    for (const label of ['Undo', 'Add window', 'Room…']) expect(button(label).disabled).toBe(true);
    await act(() => release());
    await tick();
    await tick();
    expect(callsTo('PUT', '/api/rooms/3')).toHaveLength(1);
  });
});
