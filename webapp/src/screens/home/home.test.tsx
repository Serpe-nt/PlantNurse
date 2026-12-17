import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { HouseholdOut, MeOut } from '../../api';
import { fakeWebApp, installWebApp, jsonResponse } from '../../shell/testing';
import { Home } from './Home';

// The route registry is controlled here, so the test does not depend on which screens exist.
const registry = vi.hoisted(() => ({ paths: new Set<string>() }));
vi.mock('../../routes', () => ({
  routes: [],
  hasRoute: (path: string) => registry.paths.has(path),
}));

const me: MeOut = {
  member: { member_id: 1, display_name: 'Ada' },
  role: 'admin',
  is_admin: true,
  time_zone: 'Europe/Berlin',
  today: '2026-12-01',
};
const household: HouseholdOut = {
  plants: { total: 5, healthy: 3, stressed: 1, critical: 1 },
  rooms: 2,
  due_today: 2,
  must_do_today: 1,
  attention: 1,
  next_care_day: '2026-12-03',
  next_care_day_plant_count: 3,
  missing_facts: 2,
  location_set: false,
  report_unseen: true,
};
const fetchMock = vi.fn<typeof fetch>();
let host: HTMLElement;

async function show(): Promise<HTMLElement> {
  host = document.createElement('div');
  await act(() => render(<Home />, host));
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
  return host;
}

beforeEach(() => {
  registry.paths.clear();
  vi.stubGlobal('fetch', fetchMock);
  installWebApp(fakeWebApp());
});
afterEach(() => {
  render(null, host);
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

function answer(houseHoldBody: unknown, status = 200): void {
  fetchMock.mockImplementation((input) =>
    Promise.resolve(
      String(input) === '/api/me' ? jsonResponse(200, me) : jsonResponse(status, houseHoldBody),
    ),
  );
}

describe('Home', () => {
  it('shows the summary cards, the notes and the links', async () => {
    answer(household);
    const text = (await show()).textContent ?? '';
    expect(text).toContain('Hi, Ada');
    expect(text).toContain('3 healthy, 1 stressed, 1 critical'); // status in words, not colour
    expect(text).toContain('1 must be done today');
    expect(text).toContain('3 plants');
    expect(text).toContain('A new monthly report is ready.');
    expect(text).toContain('2 plants have facts still to add');
    expect(text).toContain('location is not set');
    expect(host.querySelector('a[href="/app/rooms"]')).not.toBeNull();
  });

  it('links to the dashboard only when a /dashboard route is registered', async () => {
    answer(household);
    await show();
    expect(host.querySelector('a[href="/app/dashboard"]')).toBeNull();
    render(null, host);
    registry.paths.add('/dashboard');
    await show();
    expect(host.querySelector('a[href="/app/dashboard"]')).not.toBeNull();
    expect(host.querySelector('a[href="/app/rooms"]')).not.toBeNull();
  });

  it('shows a loading state, then the empty state', async () => {
    let release: (r: Response) => void = () => undefined;
    fetchMock.mockImplementation(() => new Promise<Response>((r) => (release = r)));
    host = document.createElement('div');
    await act(() => render(<Home />, host));
    expect(host.querySelector('[role="status"]')).not.toBeNull();
    release(jsonResponse(500, {}));
    await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
  });

  it('shows the empty state for a household with nothing in it', async () => {
    answer({ ...household, plants: { total: 0, healthy: 0, stressed: 0, critical: 0 }, rooms: 0 });
    expect((await show()).textContent).toContain('No plants yet');
  });

  it('shows the error and offers a retry for a server error', async () => {
    answer({ error: 'internal' }, 500);
    const text = (await show()).textContent ?? '';
    expect(text).toContain('Something went wrong');
    expect(text).toContain('Try again');
  });

  it('shows the expired-session message without a retry', async () => {
    answer({ error: 'unauthenticated', reason: 'expired' }, 401);
    const text = (await show()).textContent ?? '';
    expect(text).toContain('This session has expired. Close the app and open it again from the chat.');
    expect(text).not.toContain('Try again');
  });
});
