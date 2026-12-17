import { describe, expect, it } from 'vitest';
import { bars, LAYOUT, niceMax, num, scaleMax, thresholdLines, yOf } from './scale';

describe('sun chart scales', () => {
  it('rounds the top of the scale up to 1, 2, 2.5, 5 or 10 times a power of ten', () => {
    expect([0.4, 1.2, 2.2, 4.1, 7.6, 12, 26].map(niceMax)).toEqual([0.5, 2, 2.5, 5, 10, 20, 50]);
    expect(niceMax(0)).toBe(1);
  });

  it('leaves room above the highest bar and both lines', () => {
    expect(scaleMax([1, 7.5, 3], [6, 2.5])).toBeGreaterThanOrEqual(7.5);
    expect(scaleMax([1, 2], [6, 2.5])).toBeGreaterThanOrEqual(6);
  });

  it('maps 0 to the baseline and the maximum to the top, linearly', () => {
    const base = yOf(0, 10);
    const top = yOf(10, 10);
    expect(base).toBe(LAYOUT.height - LAYOUT.bottom);
    expect(top).toBe(LAYOUT.top);
    expect(yOf(5, 10)).toBeCloseTo((base + top) / 2);
    expect(yOf(99, 10)).toBe(top); // never above the frame
  });

  it('draws twelve bars January first, each inside its column, taller for more light', () => {
    const values = Array.from({ length: 12 }, (_, i) => ({ month: i + 1, value: i + 1 }));
    const drawn = bars(values, 12);
    expect(drawn).toHaveLength(12);
    expect(drawn[0]?.month).toBe(1);
    expect(drawn[11]?.height).toBeGreaterThan(drawn[0]?.height ?? 0);
    for (const b of drawn) expect(b.x).toBeGreaterThanOrEqual(b.columnX);
    expect(drawn[1]?.columnX).toBeGreaterThan(drawn[0]?.columnX ?? 0);
  });

  it('puts the survival line below the good-growth line and labels both in words', () => {
    const [good, survival] = thresholdLines({ survival: 2.5, good_growth: 6 }, 10);
    expect(good?.label).toBe('Good-growth minimum 6');
    expect(survival?.label).toBe('Survival minimum 2.5');
    expect(survival?.y).toBeGreaterThan(good?.y ?? 0); // screen y runs down
    expect(good?.y).toBeCloseTo(yOf(6, 10));
  });

  it('writes numbers in the shortest form', () => {
    expect([6, 2.5, 12.34, 0.04].map(num)).toEqual(['6', '2.5', '12.3', '0.04']);
  });
});
