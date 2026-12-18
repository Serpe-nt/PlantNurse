import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { detail, mount, unmountAll } from '../../care/testing';
import { numUnder } from '../../charts/scale';
import { ADMIN, installServer } from '../../editor/testing';
import { resetWrites } from '../../care/writes';
import { fakeWebApp, installWebApp } from '../../shell/testing';
import { PlantDetail } from './PlantDetail';

beforeEach(() => {
  resetWrites();
  installWebApp(fakeWebApp());
  URL.createObjectURL = vi.fn(() => 'blob:photo');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  unmountAll();
  vi.unstubAllGlobals();
});

describe('Q40 M085.numeric.1: a DLI under a limit never prints as the limit', () => {
  it('numUnder rounds down only when rounding would reach a limit', () => {
    expect(numUnder(5.96, [2.5, 6])).toBe('5.9');
    expect(numUnder(2.46, [2.5, 6])).toBe('2.4');
    expect(numUnder(6.04, [2.5, 6])).toBe('6');
    expect(numUnder(6, [2.5, 6])).toBe('6');
    expect(numUnder(5.94, [2.5, 6])).toBe('5.9');
    expect(numUnder(0.499, [0.5])).toBe('0.49');
    expect(numUnder(4.2, [2.5, 6])).toBe('4.2');
  });

  it.each([[5.96, 'low', 'Growing-season light 5.9 mol'], [2.46, 'too_dark', 'Growing-season light 2.4 mol']] as const)('%s reads below the limit it fails', async (dli, band, expected) => {
    const d = detail();
    installServer({
      'GET /api/me': { body: ADMIN },
      'GET /api/plants/21': { body: detail({ light: { ...d.light, basis_dli: dli, band } }) },
      'GET /api/photos/55/thumbnail': { body: {} },
    });
    const page = await mount(<PlantDetail params={{ id: '21' }} />);
    expect(page.textContent).toContain(expected);
  });
});
