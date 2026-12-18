import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ADMIN, installServer, roomOut, windowOut, type Call } from '../../editor/testing';
import type { RoomOut, RoomSaveIn } from '../../editor/types';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { RoomEditor } from './RoomEditor';

let host: HTMLElement;
let server: ReturnType<typeof installServer>;
const tick = (): Promise<void> => act(() => new Promise((resolve) => setTimeout(resolve, 0)));
async function open(): Promise<void> {
  host = document.createElement('div');
  document.body.append(host);
  await act(() => render(<RoomEditor params={{ id: '3' }} />, host));
  await tick();
  await tick();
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
const press = async (el: HTMLElement): Promise<void> => {
  await act(() => el.click());
  await tick();
};
const closeSheet = (): Promise<void> => press(document.querySelector('[aria-label="Close"]') as HTMLElement);
const callsTo = (method: string, path: string): Call[] => server.calls.filter((c) => c.method === method && c.path === path);
const answer = (extra: Parameters<typeof installServer>[0] = {}): void => {
  server = installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/rooms/3': { body: roomOut() }, ...extra });
};
const addWindowOnA = async (): Promise<void> => {
  await press(button('Add window'));
  await press(button('A · N 0°'));
  await closeSheet();
};
const screenOf = (x: number, y: number): [number, number] => [52 + x * 51.2, 52 + (4 - y) * 51.2];
async function pointer(type: string, [clientX, clientY]: [number, number], target: Element): Promise<void> {
  await act(() => {
    target.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX, clientY, pointerId: 1, buttons: type === 'pointerup' ? 0 : 1 }));
  });
}
const dragMonstera = async (): Promise<void> => {
  const hit = host.querySelector('[data-hit="plant"][data-key="21"]') as Element;
  await pointer('pointerdown', screenOf(1, 1), hit);
  await pointer('pointermove', screenOf(2, 2), hit);
  await pointer('pointerup', screenOf(2, 2), hit);
  await tick();
};

beforeEach(() => {
  localStorage.clear();
  installWebApp(fakeWebApp());
});
afterEach(async () => {
  await unmount();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('QA9 Q39: restoring a stored draft', () => {
  it('keeps a window another writer added after the draft was stored (M083.upgrade.1)', async () => {
    answer();
    await open();
    await addWindowOnA();
    await unmount();
    // Another writer saved window 15 at revision 3 while the draft sat in storage.
    answer({
      'GET /api/rooms/3': { body: roomOut({ revision: 3, windows: [windowOut({ window_id: 11 }), windowOut({ window_id: 15, wall: 'C', offset_m: 3 })] }) },
      'PUT /api/rooms/3': { body: roomOut({ revision: 4 }) },
    });
    await open();
    await press(button('Restore anyway'));
    await press(button('Save'));
    const put = callsTo('PUT', '/api/rooms/3')[0]?.body as RoomSaveIn;
    const ids = put.room.windows.map((w) => w.window_id);
    expect(ids).toContain(15);
    expect(ids).toContain(11);
    expect(ids).toHaveLength(3); // the new window rides along
  });

  it('announces the restore and keeps focus on the screen (M086.a11y.2)', async () => {
    answer();
    await open();
    await press(button('Room…'));
    const name = [...document.querySelectorAll('label.field')].find((l) => l.textContent?.includes('Name'))?.querySelector('input');
    await act(() => {
      if (!name) return;
      name.value = 'Lounge';
      name.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await closeSheet();
    await unmount();
    await open();
    const restore = button('Restore');
    restore.focus();
    await press(restore);
    expect(host.querySelector('[role="status"]')?.textContent).toContain('restored');
    expect(document.activeElement).toBe(host.querySelector('h1'));
  });
});

describe('QA9 Q39: saving', () => {
  it('does not blame someone else when an earlier save already landed (B057.outage.1)', async () => {
    let puts = 0;
    const landed = roomOut({ revision: 3, name: 'Lounge' });
    answer({
      'PUT /api/rooms/3': () => {
        puts += 1;
        // The first answer is lost on the way back although the server stored the room.
        return puts === 1 ? { status: 500, body: { error: 'internal' } } : { status: 409, body: { error: 'conflict', reason: 'room_revision', current: landed } };
      },
    });
    await open();
    await press(button('Room…'));
    const name = [...document.querySelectorAll('label.field')].find((l) => l.textContent?.includes('Name'))?.querySelector('input');
    await act(() => {
      if (!name) return;
      name.value = 'Lounge';
      name.dispatchEvent(new Event('input', { bubbles: true }));
    });
    await closeSheet();
    await press(button('Save'));
    await press(button('Save'));
    expect(puts).toBe(2);
    expect(host.textContent).not.toContain('Someone else changed');
    expect(host.textContent).toContain('already has these changes');
  });

  it('never leaves an undo step with unsaved ids after a half-done save (B056.mistakes.1)', async () => {
    answer({
      'PUT /api/rooms/3': (call) => {
        const sent = (call.body as RoomSaveIn).room.windows;
        const windows = sent.map((w, i) => ({ ...windowOut(), ...w, obstruction: windowOut().obstruction, window_id: w.window_id ?? 40 + i })) as RoomOut['windows'];
        return { body: roomOut({ revision: 3, windows }) };
      },
      'PUT /api/rooms/3/placements': { status: 500, body: { error: 'internal' } },
    });
    await open();
    await addWindowOnA();
    await dragMonstera();
    await press(button('Save')); // the room step lands, the placements step fails
    expect(callsTo('PUT', '/api/rooms/3')).toHaveLength(1);
    expect(host.querySelector('[role="alert"].error')).not.toBeNull();
    await press(button('Undo')); // takes the plant drag back
    // The room is exactly what the server holds, so there is nothing to save; a save now would delete the saved window.
    expect(button('Save').disabled).toBe(true);
  });
});
