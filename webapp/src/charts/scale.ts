import type { MonthLightOut, Thresholds } from '../care/types';
import { fmtNum, t } from '../i18n';

export interface Layout {
  width: number;
  height: number;
  left: number;
  right: number;
  top: number;
  bottom: number;
}

/** The chart's frame in SVG units; 320 wide so a 360 px screen draws it at 1:1. */
export const LAYOUT: Layout = { width: 320, height: 200, left: 30, right: 6, top: 8, bottom: 32 };

/** Shortest text of a number: one decimal from 1 up (6, 2.5, 12.3), two below 1 so a dim 0.03 is not "0". */
export const rounded = (value: number): number => Number(value.toFixed(value < 1 ? 2 : 1));
export const num = (value: number): string => fmtNum(rounded(value));

/** Like num, but a value under a limit never prints as that limit: it rounds down instead (5.96 under 6 reads 5.9). */
export function numUnder(value: number, limits: readonly number[]): string {
  const places = value < 1 ? 2 : 1;
  const shy = limits.some((limit) => value < limit && rounded(value) >= limit);
  return fmtNum(shy ? Math.floor(value * 10 ** places) / 10 ** places : rounded(value));
}

/** The scale top as is (0.05, 0.25): niceMax steps are exact, so the label must not round them. */
export const axisNum = (max: number): string => fmtNum(Number(max.toPrecision(6)));

/** The top of the scale: the smallest 1, 2, 2.5, 5 or 10 times a power of ten that holds the value. */
export function niceMax(value: number): number {
  if (!(value > 0)) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * power >= value) ?? 10;
  return step * power;
}

/** Scale top for a set of bars and optional lines: nothing is clipped. */
export function scaleMax(values: readonly number[], lines: readonly number[] = []): number {
  return niceMax(Math.max(0, ...values, ...lines) * 1.05);
}

export const yOf = (value: number, max: number, l: Layout = LAYOUT): number =>
  l.top + (1 - Math.min(Math.max(value, 0), max) / max) * (l.height - l.top - l.bottom);

export interface Bar {
  month: number;
  x: number;
  y: number;
  width: number;
  height: number;
  /** The full-height column that takes the tap. */
  columnX: number;
  columnWidth: number;
}

/** Twelve bars, January first, each in its own column. */
export function bars(values: readonly { month: number; value: number }[], max: number, l: Layout = LAYOUT): Bar[] {
  const slot = (l.width - l.left - l.right) / 12;
  const base = yOf(0, max, l);
  return values.map(({ month, value }) => {
    const y = yOf(value, max, l);
    return {
      month,
      x: l.left + (month - 1) * slot + slot * 0.18,
      y,
      width: slot * 0.64,
      height: base - y,
      columnX: l.left + (month - 1) * slot,
      columnWidth: slot,
    };
  });
}

export interface ThresholdLine {
  key: 'survival' | 'good_growth';
  value: number;
  y: number;
  /** Written out; the line style (dashed or solid) is never the only carrier. */
  label: string;
}

export function thresholdLines(thresholds: Thresholds, max: number, l: Layout = LAYOUT): ThresholdLine[] {
  return [
    { key: 'good_growth', value: thresholds.good_growth, y: yOf(thresholds.good_growth, max, l), label: t('chart.goodGrowth', { n: num(thresholds.good_growth) }) },
    { key: 'survival', value: thresholds.survival, y: yOf(thresholds.survival, max, l), label: t('chart.survival', { n: num(thresholds.survival) }) },
  ];
}

export const levelValues = (months: readonly MonthLightOut[]): { month: number; value: number }[] =>
  months.map((m) => ({ month: m.month, value: m.dli_level }));
export const sunValues = (months: readonly MonthLightOut[]): { month: number; value: number }[] =>
  months.map((m) => ({ month: m.month, value: m.sun_hours }));
