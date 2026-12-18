import { roomToScreen } from '../geometry/frame';
import type { HeatmapSpotOut, SpotKind } from '../care/types';
import { labels } from '../i18n';

/** Bin fills, darkest light first. Every bin also carries its number and its legend text (never colour alone). */
export const BIN_FILL: readonly string[] = ['#2d2a6e', '#2f6690', '#2a9d8f', '#8ab17d', '#e9c46a', '#f4a261'];

/** WCAG 2.x relative luminance of a #rrggbb colour. */
function luminance(hex: string): number {
  const n = Number.parseInt(hex.slice(1), 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  }) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Black or white, whichever has the higher WCAG contrast ratio on a hex fill. */
export function textOn(hex: string): string {
  const l = luminance(hex);
  const dark = (l + 0.05) / (luminance('#111111') + 0.05);
  const light = (1.05) / (l + 0.05);
  return dark > light ? '#111111' : '#ffffff';
}

export const binFill = (bin: number): string => BIN_FILL[Math.min(Math.max(bin, 0), BIN_FILL.length - 1)] as string;

const SAME_HEIGHT_M = 0.005;

/**
 * What the height selector leaves on the map: sill spots always (their canopy is 0.2 m above the sill, whatever
 * the selector says); wall-band and plant spots only at the chosen height.
 */
export function visibleSpots(spots: readonly HeatmapSpotOut[], height: number): HeatmapSpotOut[] {
  return spots.filter((s) => s.kind === 'sill' || Math.abs(s.height_m - height) < SAME_HEIGHT_M);
}

export const SPOT_NAME = labels<SpotKind>('spot');

export interface Marker {
  spot: HeatmapSpotOut;
  px: number;
  py: number;
  bin: number;
  dli: number;
}

/** Where each visible spot is drawn for a month (1..12): through frame.ts, the only coordinate code. */
export function layoutMarkers(
  room: { depth_m: number },
  spots: readonly HeatmapSpotOut[],
  month: number,
  scale: number,
  pad: number,
): Marker[] {
  return spots.map((spot) => {
    const [px, py] = roomToScreen(room, spot.x_m, spot.y_m, scale, pad);
    return { spot, px, py, bin: spot.bins[month - 1] ?? 0, dli: spot.dli_level[month - 1] ?? 0 };
  });
}

/** The marker nearest to a tap, within `reach` px (22 px each way is a 44 px target). */
export function nearestMarker(markers: readonly Marker[], x: number, y: number, reach = 22): Marker | null {
  let best: Marker | null = null;
  let bestDistance = reach;
  for (const m of markers) {
    const d = Math.hypot(m.px - x, m.py - y);
    if (d <= bestDistance) {
      best = m;
      bestDistance = d;
    }
  }
  return best;
}

/** Pixels per metre so the room fits the width and the height. */
export function fitScale(room: { width_m: number; depth_m: number }, width: number, maxHeight: number, pad: number): number {
  return Math.max(1, Math.min((width - 2 * pad) / room.width_m, (maxHeight - 2 * pad) / room.depth_m));
}

/** Marker radius: up to 14 px, smaller when spots crowd each other. */
export function markerRadius(markers: readonly Marker[]): number {
  let nearest = Infinity;
  for (const [i, a] of markers.entries()) {
    for (const b of markers.slice(i + 1)) nearest = Math.min(nearest, Math.hypot(a.px - b.px, a.py - b.py));
  }
  return Math.max(6, Math.min(14, nearest / 2.2));
}
