import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ADMIN, installServer } from '../../editor/testing';
import type { RoomsOut } from '../../editor/types';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { Rooms } from './Rooms';

const rooms: RoomsOut = {
  rooms: [
    { room_id: 1, name: 'Balcony', kind: 'outdoor', rotation_deg: 270, revision: 1, plant_count: 1, plants: [{ plant_id: 31, nickname: 'Basil', status: 'healthy' }] },
    { room_id: 3, name: 'Living room', kind: 'indoor', rotation_deg: 0, revision: 2, plant_count: 2, plants: [] },
    { room_id: 4, name: 'Study', kind: 'indoor', rotation_deg: 90, revision: 1, plant_count: 1, plants: [] },
  ],
};
let host: HTMLElement;

beforeEach(() => installWebApp(fakeWebApp()));
afterEach(() => {
  render(null, host);
  vi.unstubAllGlobals();
});

async function show(): Promise<HTMLElement> {
  host = document.createElement('div');
  await act(() => render(<Rooms />, host));
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
  return host;
}

describe('the rooms list', () => {
  it('lists rooms with plant counts, each opening its editor', async () => {
    installServer({ 'GET /api/rooms': { body: rooms }, 'GET /api/me': { body: ADMIN } });
    const page = await show();
    const links = [...page.querySelectorAll('a.row')].map((a) => [a.textContent, a.getAttribute('href')]);
    expect(links[0]).toEqual(['Living room2 plants · wall A faces N 0°›', '/app/rooms/3']);
    expect(links[1]).toEqual(['Study1 plant · wall A faces E 90°›', '/app/rooms/4']);
  });

  it('lists outdoor plants separately, each opening the outdoor form', async () => {
    installServer({ 'GET /api/rooms': { body: rooms } });
    const page = await show();
    expect(page.textContent).toContain('Outdoor plants');
    const link = [...page.querySelectorAll('a.row')].find((a) => a.textContent?.includes('Basil'));
    expect(link?.getAttribute('href')).toBe('/app/plants/31/outdoor');
    expect(link?.textContent).toContain('Balcony · faces W 270°');
    expect(page.querySelectorAll('a[href="/app/rooms/1"]').length).toBe(0); // the balcony is not a room editor
  });

  it('says so when there are no rooms, and shows an error with a retry', async () => {
    installServer({ 'GET /api/rooms': { body: { rooms: [] } } });
    expect((await show()).textContent).toContain('No rooms yet');
    render(null, host);
    installServer({ 'GET /api/rooms': { status: 500, body: { error: 'internal' } } });
    const page = await show();
    expect(page.textContent).toContain('Something went wrong');
    expect(page.textContent).toContain('Try again');
  });
});
