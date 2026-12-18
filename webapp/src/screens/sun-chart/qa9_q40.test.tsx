import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mount, monthly, unmountAll } from '../../care/testing';
import { installServer } from '../../editor/testing';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { SunChartScreen } from './SunChartScreen';

describe('Q40 M086.a11y.1: the current month on the chips', () => {
  beforeEach(() => installWebApp(fakeWebApp()));
  afterEach(() => {
    unmountAll();
    vi.unstubAllGlobals();
  });

  it('is in text and aria-current, and only on that chip', async () => {
    installServer({ 'GET /api/plants/21/light/monthly': { body: monthly() } });
    const page = await mount(<SunChartScreen params={{ id: '21' }} />);
    const chips = [...page.querySelectorAll<HTMLButtonElement>('.month-chip')];
    const current = chips.filter((c) => c.getAttribute('aria-current') !== null);
    expect(current).toHaveLength(1);
    expect(current[0]?.textContent).toContain('Dec');
    expect(current[0]?.querySelector('.sr-only')?.textContent).toContain('this month');
    expect(current[0]?.querySelector('[aria-hidden="true"]')?.textContent).toContain('•');
    expect(chips.filter((c) => c.textContent?.includes('this month'))).toHaveLength(1);
  });
});
