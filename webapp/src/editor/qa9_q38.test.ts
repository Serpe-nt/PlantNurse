import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { draftOf, type PlantDraft } from './model';
import { roomOut } from './testing';
import { firstProblem } from './validate';

const read = (rel: string): string => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const ui = read('../ui/ui.css');
const editor = read('./editor.css');

const channel = (c: number): number => {
  const s = c / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
};
const lum = (h: string): number => {
  const n = parseInt(h.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
};
const ratio = (a: string, b: string): number => {
  const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};
/** Every value a fallback variable takes across the light, dark and prefers-color-scheme blocks. */
const values = (name: string): string[] => [...ui.matchAll(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`, 'g'))].map((m) => m[1]!);

describe('QA9 Q38: contrast (M082.a11y.1, M082.a11y.2, M083.a11y.1)', () => {
  it('the selected option label and its hint reach 4.5:1 on every fallback accent', () => {
    for (const accent of values('fb-button')) expect(ratio('#ffffff', accent)).toBeGreaterThanOrEqual(4.5);
    expect(editor).not.toMatch(/\.choice-hint\s*\{[^}]*opacity/);
  });

  it('the hint colour reaches 4.5:1 on the page background of each theme', () => {
    const hints = values('fb-hint');
    const pages = values('fb-secondary-bg');
    expect(hints).toHaveLength(pages.length);
    hints.forEach((hint, i) => expect(ratio(hint, pages[i]!)).toBeGreaterThanOrEqual(4.5));
  });
});

describe('QA9 Q38: canopy limits (M083.limits.1, M083.limits.2)', () => {
  const room = (patch: Partial<PlantDraft>) => {
    const draft = draftOf(roomOut({ windows: [] }));
    return { ...draft, plants: [{ ...draft.plants[0]!, ...patch }, draft.plants[1]!] };
  };

  it('refuses a typed canopy width of zero, as the server does', () => {
    expect(firstProblem(room({ width_is_estimate: false, canopy_width_m: 0 }))).toContain('width');
  });

  it('refuses an exact canopy height of zero', () => {
    expect(firstProblem(room({ height_preset: 'exact', canopy_height_m: 0, height_is_estimate: false }))).toContain('height');
  });

  it('still accepts a positive width and an estimated or empty width', () => {
    expect(firstProblem(room({ width_is_estimate: false, canopy_width_m: 0.4 }))).toBeNull();
    expect(firstProblem(room({ width_is_estimate: true, canopy_width_m: 0 }))).toBeNull();
    expect(firstProblem(room({ width_is_estimate: false, canopy_width_m: null }))).toBeNull();
  });
});
