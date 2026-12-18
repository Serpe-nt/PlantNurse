import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ADMIN, installServer, roomOut } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { RoomEditor } from './RoomEditor';

// B058.outage.1: a drag made while a save is in flight must not commit a copy of the pre-save draft afterwards.
let host: HTMLElement;
const tick = (): Promise<void> => act(() => new Promise((resolve) => setTimeout(resolve, 0)));
const button = (label: string): HTMLButtonElement => {
  const found = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === label);
  if (!found) throw new Error(`no button "${label}" in: ${host.textContent}`);
  return found;
};
const screenOf = (x: number, y: number): [number, number] => [52 + x * 51.2, 52 + (4 - y) * 51.2];
async function pointer(type: string, [clientX, clientY]: [number, number], target: Element): Promise<void> {
  await act(() => {
    target.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX, clientY, pointerId: 1, buttons: type === 'pointerup' ? 0 : 1 }));
  });
}
const hit = (): Element | null => host.querySelector('[data-hit="plant"][data-key="21"]');
const svg = (): Element => host.querySelector('svg') as Element;

/** The server answers at once, except that the room save waits for `release()`. */
function slowSave(): { release: () => void } {
  installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/rooms/3': { body: roomOut() } });
  const inner = globalThis.fetch;
  let release = (): void => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === 'PUT') {
      await gate;
      return new Response(JSON.stringify(roomOut({ revision: 3 })), { status: 200, headers: { 'content-type': 'application/json' } });
    }
    return inner(input, init);
  });
  return { release };
}

beforeEach(async () => {
  localStorage.clear();
  installWebApp(fakeWebApp());
  host = document.createElement('div');
  document.body.append(host);
});
afterEach(async () => {
  await act(() => render(null, host));
  host.remove();
  vi.unstubAllGlobals();
  localStorage.clear();
});

async function openAndMove(): Promise<void> {
  await act(() => render(<RoomEditor params={{ id: '3' }} />, host));
  await tick();
  await tick();
  await pointer('pointerdown', screenOf(1, 1), hit() as Element);
  await pointer('pointermove', screenOf(2, 2), svg());
  await pointer('pointerup', screenOf(2, 2), svg());
}

describe('QA9 Q38: a drag during a save', () => {
  it('cannot start while the save is in flight', async () => {
    const { release } = slowSave();
    await openAndMove();
    await act(() => button('Save').click());
    await tick();
    expect(hit()).toBeNull(); // no drag handle while the screen is read-only
    release();
    await tick();
    await tick();
    expect(button('Save').disabled).toBe(true); // nothing left unsaved
  });

  it('drops a drag that began before the save and ends after it', async () => {
    const { release } = slowSave();
    await openAndMove();
    await pointer('pointerdown', screenOf(2, 2), hit() as Element);
    await pointer('pointermove', screenOf(3, 3), svg());
    await act(() => button('Save').click());
    await tick();
    release();
    await tick();
    await tick();
    await pointer('pointermove', screenOf(3, 2), svg());
    await pointer('pointerup', screenOf(3, 2), svg());
    await tick();
    expect(button('Save').disabled).toBe(true); // the stale pre-save copy was not committed over the saved room
  });
});
