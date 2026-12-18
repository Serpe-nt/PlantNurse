import { describe, expect, it } from 'vitest';
import { BIN_FILL, textOn } from './heatmap';

// WCAG 2.x relative luminance and contrast ratio for #rrggbb colours.
function lum(hex: string): number {
  const n = Number.parseInt(hex.slice(1), 16);
  const ch = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * ch[0]! + 0.7152 * ch[1]! + 0.0722 * ch[2]!;
}
function contrast(a: string, b: string): number {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

describe('M081.a11y.1: bin number text contrast', () => {
  it.each(BIN_FILL.map((fill, bin) => [bin, fill] as const))('bin %i (%s) text meets 4.5:1', (_bin, fill) => {
    expect(contrast(fill, textOn(fill))).toBeGreaterThanOrEqual(4.5);
  });

  it('picks the better of black and white, not a brightness threshold', () => {
    expect(textOn('#2a9d8f')).toBe('#111111');
    expect(textOn('#2d2a6e')).toBe('#ffffff');
    expect(textOn('#f4a261')).toBe('#111111');
  });
});
