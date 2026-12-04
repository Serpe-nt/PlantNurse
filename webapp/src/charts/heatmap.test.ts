import { describe, expect, it, vi } from 'vitest';
import { spot } from '../care/testing';
import { roomToScreen } from '../geometry/frame';
import { binFill, BIN_FILL, fitScale, layoutMarkers, markerRadius, nearestMarker, textOn, visibleSpots } from './heatmap';
import { drawScene } from './heatmapDraw';

const spots = [
  spot({ spot_id: 'sill', kind: 'sill', height_m: 1 }),
  spot({ spot_id: 'w03', kind: 'wall_band', height_m: 0.3 }),
  spot({ spot_id: 'w08', kind: 'wall_band', height_m: 0.8 }),
  spot({ spot_id: 'p12', kind: 'plant', height_m: 1.2, plant_id: 5 }),
  spot({ spot_id: 'p08', kind: 'plant', height_m: 0.8, plant_id: 6 }),
];

describe('the height selector', () => {
  it('keeps sill spots whatever the height, and only the chosen height for wall-band and plant spots', () => {
    for (const h of [0.3, 0.8, 1.2]) expect(visibleSpots(spots, h).map((s) => s.spot_id)).toContain('sill');
    expect(visibleSpots(spots, 0.3).map((s) => s.spot_id)).toEqual(['sill', 'w03']);
    expect(visibleSpots(spots, 0.8).map((s) => s.spot_id)).toEqual(['sill', 'w08', 'p08']);
    expect(visibleSpots(spots, 1.2).map((s) => s.spot_id)).toEqual(['sill', 'p12']);
  });
});

describe('the colour mapping', () => {
  it('has one fill per legend bin, clamped at both ends, with readable text on each', () => {
    expect(BIN_FILL).toHaveLength(6);
    expect(binFill(-1)).toBe(BIN_FILL[0]);
    expect(binFill(9)).toBe(BIN_FILL[5]);
    expect(new Set(BIN_FILL).size).toBe(6);
    expect(textOn('#2d2a6e')).toBe('#ffffff');
    expect(textOn('#f4a261')).toBe('#111111');
  });
});

describe('marker layout goes through frame.ts', () => {
  const room = { width_m: 5, depth_m: 4 };
  it('places a spot where roomToScreen says: wall A (y = depth) at the top, y running up the room', () => {
    const markers = layoutMarkers(room, [spot({ x_m: 0, y_m: 4 }), spot({ x_m: 5, y_m: 0 })], 1, 50, 10);
    expect([markers[0]?.px, markers[0]?.py]).toEqual([10, 10]);
    expect([markers[1]?.px, markers[1]?.py]).toEqual(roomToScreen(room, 5, 0, 50, 10));
    expect(markers[1]?.py).toBeGreaterThan(markers[0]?.py ?? 0);
  });

  it('reads the month and its bin from the 12-value arrays, January first', () => {
    const s = spot({ dli_level: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12], bins: [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5] });
    const [m] = layoutMarkers(room, [s], 3, 50, 10);
    expect([m?.dli, m?.bin]).toEqual([3, 1]);
  });

  it('finds the nearest marker within reach and nothing farther', () => {
    const markers = layoutMarkers(room, [spot({ spot_id: 'a', x_m: 1, y_m: 1 }), spot({ spot_id: 'b', x_m: 2, y_m: 1 })], 1, 50, 10);
    const a = markers[0];
    expect(nearestMarker(markers, (a?.px ?? 0) + 5, a?.py ?? 0)?.spot.spot_id).toBe('a');
    expect(nearestMarker(markers, (a?.px ?? 0) - 40, a?.py ?? 0)).toBeNull();
  });

  it('fits the room to the width and the height, and shrinks markers that crowd', () => {
    expect(fitScale({ width_m: 5, depth_m: 4 }, 300, 1000, 10)).toBeCloseTo(56);
    expect(fitScale({ width_m: 5, depth_m: 4 }, 1000, 220, 10)).toBeCloseTo(50);
    const close = layoutMarkers(room, [spot({ x_m: 1, y_m: 1 }), spot({ x_m: 1.1, y_m: 1 })], 1, 50, 10);
    expect(markerRadius(close)).toBeLessThan(14);
    expect(markerRadius(layoutMarkers(room, [spot()], 1, 50, 10))).toBe(14);
  });
});

describe('the canvas drawing', () => {
  it('draws every marker at its frame position with its bin number, a ring for a suitable spot and a cross for the plant', () => {
    const room = { width_m: 5, depth_m: 4, height_m: 2.6, rotation_deg: 0, windows: [] };
    const markers = layoutMarkers(room, [spot({ x_m: 1, y_m: 1, suitable: true, bins: Array.from({ length: 12 }, () => 4) })], 1, 50, 10);
    const arcs: number[][] = [];
    const texts: string[] = [];
    const ctx = {
      beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), closePath: vi.fn(), rect: vi.fn(), fill: vi.fn(), stroke: vi.fn(), fillRect: vi.fn(),
      setLineDash: vi.fn(), save: vi.fn(), restore: vi.fn(),
      arc: (x: number, y: number, r: number) => void arcs.push([x, y, r]),
      fillText: (t: string) => void texts.push(t),
      fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: 'left' as CanvasTextAlign, textBaseline: 'top' as CanvasTextBaseline, lineCap: 'butt' as CanvasLineCap,
    };
    const colors = { text: '#000', card: '#fff', hint: '#888', accent: '#08f' };
    drawScene(ctx, { room, markers, scale: 50, pad: 10, radius: 14, colors, selectedSpotId: null, current: { x_m: 2, y_m: 2 } }, 280, 240);
    const [px, py] = roomToScreen(room, 1, 1, 50, 10);
    expect(arcs.some(([x, y, r]) => x === px && y === py && r === 19)).toBe(true); // the suitable ring
    expect(texts).toContain('4'); // the bin number
    expect(texts).toContain('now'); // the plant's current spot
    expect(texts.some((t) => t.startsWith('A · '))).toBe(true); // wall names with their compass direction
  });
});
