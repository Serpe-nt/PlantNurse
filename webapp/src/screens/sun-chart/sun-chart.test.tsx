import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { button, click, mount, monthly, unmountAll } from '../../care/testing';
import { installServer } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { COPERNICUS } from '../../charts/Attribution';
import { SunChartScreen } from './SunChartScreen';

beforeEach(() => installWebApp(fakeWebApp()));
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});
const show = (body: unknown = monthly()): Promise<HTMLElement> => {
  installServer({ 'GET /api/plants/21/light/monthly': { body } });
  return mount(<SunChartScreen params={{ id: '21' }} />);
};

describe('the sun chart screen', () => {
  it('draws twelve bars against two labelled lines, marks the current month and carries the Copernicus line', async () => {
    const page = await show();
    expect(page.querySelectorAll('svg')).toHaveLength(2);
    expect(page.querySelectorAll('.chart .bar')).toHaveLength(24);
    const text = page.textContent ?? '';
    expect(text).toContain('Good-growth minimum 6');
    expect(text).toContain('Survival minimum 2.5');
    expect(page.querySelectorAll('.threshold')).toHaveLength(2); // the second chart has none
    expect(page.querySelectorAll('.bar-current')).toHaveLength(2); // December in both charts
    expect(text).toContain('▲ now');
    expect(text).toContain(COPERNICUS);
    expect(text).toContain('Generated using Copernicus Climate Change Service information');
  });

  it('starts on the current month and shows another month, with its tilted-plane value, on a tap', async () => {
    const page = await show();
    expect(page.querySelector('section[aria-live]')?.textContent).toContain('December (this month)');
    await click(button(page, 'Jun'));
    const detail = page.querySelector('section[aria-live]')?.textContent ?? '';
    expect(detail).toContain('June');
    expect(detail).toContain('Level plane at the canopy: 7.5 mol/m²/day');
    expect(detail).toContain('Tilted plane: 9.8 mol/m²/day (extra information)');
    expect(detail).toContain('Direct sun: 2 hours a day');
    expect(page.querySelector('.month-chip[aria-pressed="true"]')?.textContent).toBe('Jun');
  });

  it('explains direct sun and says low light is judged on the six brightest months', async () => {
    const text = (await show()).textContent ?? '';
    expect(text).toContain('at least 120 W/m²');
    expect(text).toContain('mean of the six brightest months');
  });

  it('marks estimates only when the flags are set', async () => {
    const flagged = (await show(monthly({ thresholds_are_estimate: true, height_is_estimate: true }))).textContent ?? '';
    expect(flagged).toContain('nobody has reviewed');
    expect(flagged).toContain('plant height was not entered');
    unmountAll();
    const plain = (await show()).textContent ?? '';
    expect(plain).not.toContain('nobody has reviewed');
    expect(plain).not.toContain('not entered');
  });

  it('draws no lines for an unknown species and says why', async () => {
    const page = await show(monthly({ thresholds: null, light_class: null }));
    expect(page.querySelectorAll('.threshold')).toHaveLength(0);
    expect(page.textContent).toContain('The species is unknown');
  });

  it('shows the reason when there is no light yet, still with the acknowledgement', async () => {
    const page = await show({ ...monthly(), state: 'not_available', reason: 'no_location', months: [] });
    expect(page.textContent).toContain('The household location is not set yet.');
    expect(page.textContent).toContain(COPERNICUS);
  });
});
