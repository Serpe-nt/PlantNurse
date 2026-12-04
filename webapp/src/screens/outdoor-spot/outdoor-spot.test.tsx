import { render } from 'preact';
import { act } from 'preact/test-utils';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ADMIN, HELPER, installServer, spotOut } from '../../editor/testing';
import type { OutdoorSpotIn } from '../../editor/types';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { OutdoorSpot } from './OutdoorSpot';

let host: HTMLElement;
const tick = (): Promise<void> => act(() => new Promise((resolve) => setTimeout(resolve, 0)));

async function open(): Promise<HTMLElement> {
  host = document.createElement('div');
  document.body.append(host);
  await act(() => render(<OutdoorSpot params={{ id: '31' }} />, host));
  await tick();
  await tick();
  return host;
}
const button = (label: string): HTMLButtonElement => {
  const found = [...host.querySelectorAll('button')].find((b) => b.textContent?.replace(/\s+/g, ' ').trim() === label);
  if (!found) throw new Error(`no button "${label}"`);
  return found;
};
const press = async (el: HTMLElement): Promise<void> => {
  await act(() => el.click());
  await tick();
};
const type = async (label: string, value: string): Promise<void> => {
  const input = [...host.querySelectorAll('label.field')].find((l) => l.textContent?.includes(label))?.querySelector('input');
  if (!input) throw new Error(`no field "${label}"`);
  await act(() => {
    input.value = value;
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
};

beforeEach(() => installWebApp(fakeWebApp()));
afterEach(() => {
  render(null, host);
  host.remove();
  vi.unstubAllGlobals();
});

describe('the outdoor spot form', () => {
  it('shows the saved answers: eight compass buttons, slab, railing by type only', async () => {
    installServer({ 'GET /api/me': { body: ADMIN }, 'GET /api/plants/31/outdoor': { body: spotOut() } });
    const page = await open();
    expect(page.querySelectorAll('[aria-label="Which way it faces"] button').length).toBe(8);
    expect(button('W').getAttribute('aria-checked')).toBe('true'); // 270 degrees
    expect(button('Glass').getAttribute('aria-checked')).toBe('true');
    expect(page.textContent).toContain('Slab or balcony above');
    expect(page.textContent).toContain('apply to the other plants here too: Rosemary');
    expect(page.textContent).not.toMatch(/transmittance|0\.8\b/i);
  });

  it('fills in and saves facing, distance, slab and railing', async () => {
    const saved = spotOut({ room_revision: 5, facing_deg: 135, distance_m: 0.7, slab_above: false, railing: 'solid', railing_height_m: 1.1, railing_distance_m: 1.2 });
    const server = installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/31/outdoor': { body: spotOut() },
      'PUT /api/plants/31/outdoor': { body: saved },
    });
    await open();
    await press(button('SE'));
    await type('Distance of the plant', '0.7');
    await press(button('No'));
    await press(button('Solid'));
    await type('Railing height', '1.1');
    await type('Railing distance', '1.2');
    await press(button('Save'));
    const put = server.calls.find((c) => c.method === 'PUT');
    expect(put?.body).toEqual({
      expected_room_revision: 4,
      facing_deg: 135,
      distance_m: 0.7,
      canopy_height_m: null, // not changed by the member
      slab_above: false,
      slab_height_m: 2.5,
      slab_depth_m: 1.5,
      railing: 'solid',
      railing_height_m: 1.1,
      railing_distance_m: 1.2,
    } satisfies OutdoorSpotIn);
    expect(host.textContent).toContain('Saved.');
  });

  it('sends the canopy height only when the member changed it', async () => {
    const server = installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/31/outdoor': { body: spotOut({ height_is_estimate: true }) },
      'PUT /api/plants/31/outdoor': { body: spotOut() },
    });
    await open();
    await type('Canopy height', '0.65');
    await press(button('Save'));
    expect((server.calls.find((c) => c.method === 'PUT')?.body as OutdoorSpotIn).canopy_height_m).toBe(0.65);
  });

  it('takes a typed azimuth', async () => {
    const server = installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/31/outdoor': { body: spotOut() },
      'PUT /api/plants/31/outdoor': { body: spotOut() },
    });
    await open();
    await type('Or type the azimuth', '200');
    expect(host.textContent).toContain('now S 200°');
    await press(button('Save'));
    expect((server.calls.find((c) => c.method === 'PUT')?.body as OutdoorSpotIn).facing_deg).toBe(200);
  });

  it('shows the current spot when someone else changed it', async () => {
    installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/31/outdoor': { body: spotOut() },
      'PUT /api/plants/31/outdoor': { status: 409, body: { error: 'conflict', reason: 'room_revision', current: spotOut({ room_revision: 9, facing_deg: 90 }) } },
    });
    await open();
    await press(button('S'));
    await press(button('Save'));
    expect(host.textContent).toContain('Someone else changed this spot');
    expect(button('E').getAttribute('aria-checked')).toBe('true');
  });

  it('names the field when the server refuses a value', async () => {
    installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/31/outdoor': { body: spotOut() },
      'PUT /api/plants/31/outdoor': { status: 422, body: { error: 'validation_failed', field: 'distance_m', reason: 'outside_floor' } },
    });
    await open();
    await type('Distance of the plant', '9');
    await press(button('Save'));
    expect(host.textContent).toContain('Distance from the wall is outside the floor.');
  });

  it('is a plain read-only view for a helper', async () => {
    installServer({ 'GET /api/me': { body: HELPER }, 'GET /api/plants/31/outdoor': { body: spotOut({ height_is_estimate: true }) } });
    const page = await open();
    expect(page.querySelectorAll('input, [role="radio"]').length).toBe(0);
    expect(page.textContent).toContain('W 270°');
    expect(page.textContent).toContain('about 0.4 m, estimated');
    expect(page.textContent).toContain('Glass, 1 m high, 1.5 m from the wall');
    expect([...page.querySelectorAll('button')].some((b) => b.textContent === 'Save')).toBe(false);
  });
});
