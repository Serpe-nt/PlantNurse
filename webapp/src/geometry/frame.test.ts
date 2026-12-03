import { describe, expect, it } from 'vitest';
import {
  bearingOnScreen,
  checkWindows,
  compass8,
  dialAzimuth,
  enuToRoom,
  inwardOnScreen,
  mod360,
  northArrowRotation,
  roomToEnu,
  roomToScreen,
  screenSide,
  screenToRoom,
  vectorAzimuth,
  wallAzimuth,
  wallLabel,
  windowFitError,
  windowSpan,
  type RoomFrame,
  type Wall,
  type WindowFrame,
} from './frame';

const near = (actual: number, expected: number, tolerance = 1e-9): void => {
  expect(Math.abs(actual - expected)).toBeLessThanOrEqual(tolerance);
};
const room = (rotation_deg: number): RoomFrame => ({ width_m: 4, depth_m: 5, height_m: 2.6, rotation_deg });
const window: WindowFrame = { wall: 'A', offset_m: 1, width_m: 1.2, height_m: 1.4, sill_m: 0.85, reveal_depth_m: 0.2 };

describe('the four worked examples', () => {
  const table: Array<[number, [number, number, number, number], [number, number], [number, number]]> = [
    [0, [0, 90, 180, 270], [1, 0], [0, 1]],
    [30, [30, 120, 210, 300], [0.8660254037844387, -0.5], [0.5, 0.8660254037844387]],
    [90, [90, 180, 270, 0], [0, -1], [1, 0]],
    [270, [270, 0, 90, 180], [0, 1], [-1, 0]],
  ];
  it.each(table)('rotation %i: wall azimuths and both axis vectors', (rotation, walls, xAxis, yAxis) => {
    (['A', 'B', 'C', 'D'] as Wall[]).forEach((wall, i) => near(wallAzimuth(rotation, wall), walls[i] as number));
    const [ex, ny] = roomToEnu(rotation, 1, 0);
    near(ex, xAxis[0]);
    near(ny, xAxis[1]);
    const [ey, nn] = roomToEnu(rotation, 0, 1);
    near(ey, yAxis[0]);
    near(nn, yAxis[1]);
  });

  it('labels the walls with their compass direction', () => {
    expect(wallLabel(0, 'B')).toBe('B · E 90°');
    expect(wallLabel(30, 'A')).toBe('A · NE 30°');
    expect(wallLabel(90, 'D')).toBe('D · N 0°');
    expect(wallLabel(270, 'C')).toBe('C · E 90°');
  });
});

describe('compass and azimuth', () => {
  it('bins azimuths in 45 degree steps around each point', () => {
    expect(compass8(22.4999)).toBe('n');
    expect(compass8(22.5)).toBe('ne');
    expect(compass8(337.5)).toBe('n');
    expect(compass8(359.9)).toBe('n');
    expect(compass8(-10)).toBe('n');
    expect(compass8(210)).toBe('sw');
  });

  it('gives the azimuth of a room-frame vector', () => {
    near(vectorAzimuth(0, 1, 0), 90);
    near(vectorAzimuth(90, 0, 1), 90);
    near(vectorAzimuth(30, 0, 1), 30);
    near(vectorAzimuth(270, 0, 1), 270);
  });

  it('turns the north arrow r degrees counter-clockwise (rotation 90: north points left)', () => {
    expect(northArrowRotation(90)).toBe(-90);
    near(bearingOnScreen(90, 0), 270); // north is 270 degrees clockwise from screen-up: left
    near(bearingOnScreen(90, 90), 0); // east is up when wall A faces east
    near(bearingOnScreen(0, 90), 90);
  });

  it('reads a compass dial drag as an azimuth', () => {
    near(dialAzimuth(0, -10), 0);
    near(dialAzimuth(10, 0), 90);
    near(dialAzimuth(0, 10), 180);
    near(dialAzimuth(-10, 0), 270);
  });
});

describe('the ENU transform', () => {
  it.each([0, 30, 90, 210, 270, 359])('round-trips room to ENU and back at rotation %i', (rotation) => {
    for (const [x, y] of [[0, 0], [4, 5], [1.234, 3.9], [3.999, 0.001]] as const) {
      const [e, n] = roomToEnu(rotation, x, y);
      const [bx, by] = enuToRoom(rotation, e, n);
      near(bx, x);
      near(by, y);
    }
  });
});

describe('the window offset convention (4 m x 5 m room, 1.2 m window at offset 1.0)', () => {
  it('spans x 1.0-2.2 at y = 5 on wall A and drawn at the matching screen positions', () => {
    const span = windowSpan(room(0), window);
    expect(span.start).toEqual([1, 5]);
    near(span.end[0], 2.2);
    near(span.end[1], 5);
    expect(span.outerStart).toEqual([1, 5.2]);
    expect(roomToScreen(room(0), ...span.start, 100)).toEqual([100, 0]);
    near(roomToScreen(room(0), ...span.end, 100)[0], 220);
    near(roomToScreen(room(0), ...span.end, 100)[1], 0);
  });

  it('spans y 1.0-2.2 at x = 4 on wall B, bottom to top on screen', () => {
    const span = windowSpan(room(0), { ...window, wall: 'B' });
    expect(span.start).toEqual([4, 1]);
    expect(span.end[0]).toBe(4);
    near(span.end[1], 2.2);
    expect(span.outerStart).toEqual([4.2, 1]);
    expect(roomToScreen(room(0), ...span.start, 100)).toEqual([400, 400]);
    const end = roomToScreen(room(0), ...span.end, 100);
    near(end[0], 400);
    near(end[1], 280); // the end is higher on screen: offsets on B run bottom to top
  });

  it('measures walls C from x = 0 and D from y = 0, with the outer face outward', () => {
    expect(windowSpan(room(0), { ...window, wall: 'C' }).start).toEqual([1, 0]);
    expect(windowSpan(room(0), { ...window, wall: 'C' }).outerStart).toEqual([1, -0.2]);
    expect(windowSpan(room(0), { ...window, wall: 'D' }).start).toEqual([0, 1]);
    expect(windowSpan(room(0), { ...window, wall: 'D' }).outerStart).toEqual([-0.2, 1]);
  });

  it('puts wall A at the top and wall B on the right', () => {
    expect([screenSide('A'), screenSide('B'), screenSide('C'), screenSide('D')]).toEqual([
      'top',
      'right',
      'bottom',
      'left',
    ]);
    const [, topY] = roomToScreen(room(0), 2, 5, 100); // wall A is y = D
    const [rightX] = roomToScreen(room(0), 4, 2, 100); // wall B is x = W
    expect(topY).toBe(0);
    expect(rightX).toBe(400);
  });

  it('points into the room from each wall on screen', () => {
    expect(inwardOnScreen('A')).toEqual([0, 1]); // wall A is at the top: inward is down
    expect(inwardOnScreen('B')).toEqual([-1, 0]); // wall B is at the right: inward is left
    expect(inwardOnScreen('C')).toEqual([0, -1]);
    expect(inwardOnScreen('D')).toEqual([1, 0]);
  });

  it('keeps the vertical extent from the sill and reports the outward direction', () => {
    const span = windowSpan(room(30), { ...window, wall: 'B' });
    near(span.zBottom, 0.85);
    near(span.zTop, 2.25);
    near(span.outwardAzimuth, 120);
    expect(span.facing).toBe('se');
    expect(span.outwardNormal).toEqual([1, 0]);
  });
});

describe('the fit rule', () => {
  it('rejects a window that runs past the end of its wall', () => {
    // 3.0 + 1.2 > 4 on walls A and C; 3.0 + 1.2 <= 5 on B and D
    const late = { ...window, offset_m: 3 };
    expect(windowFitError(room(0), { ...late, wall: 'A' })).toEqual({ index: 0, field: 'offset_m', reason: 'exceeds_wall' });
    expect(windowFitError(room(0), { ...late, wall: 'C' })?.reason).toBe('exceeds_wall');
    expect(windowFitError(room(0), { ...late, wall: 'B' })).toBeNull();
    expect(windowFitError(room(0), { ...late, wall: 'D' })).toBeNull();
  });

  it('compares in whole millimetres, so touching the end is fine', () => {
    expect(windowFitError(room(0), { ...window, offset_m: 2.8 })).toBeNull(); // 2.8 + 1.2 = 4.0 exactly
    expect(windowFitError(room(0), { ...window, offset_m: 2.8004 })).toBeNull(); // rounds to 2.800
    expect(windowFitError(room(0), { ...window, offset_m: 2.801 })?.reason).toBe('exceeds_wall');
  });

  it('checks the ceiling, the reveal, signs and sizes in the contract order', () => {
    expect(windowFitError(room(0), { ...window, sill_m: 1.3 })).toEqual({ index: 0, field: 'height_m', reason: 'exceeds_ceiling' });
    expect(windowFitError(room(0), { ...window, reveal_depth_m: 1.5 })?.field).toBe('reveal_depth_m');
    expect(windowFitError(room(0), { ...window, offset_m: -0.1 })?.reason).toBe('negative');
    expect(windowFitError(room(0), { ...window, width_m: 0 })?.reason).toBe('not_positive');
  });

  it('allows touching windows on one wall and rejects an overlap, naming the later one', () => {
    const first = { ...window, offset_m: 0 };
    expect(checkWindows(room(0), [first, { ...window, offset_m: 1.2 }])).toBeNull();
    expect(checkWindows(room(0), [first, { ...window, offset_m: 1.1 }])).toEqual({
      index: 1,
      field: 'offset_m',
      reason: 'overlaps_window',
    });
    expect(checkWindows(room(0), [first, { ...window, wall: 'C', offset_m: 0.5 }])).toBeNull();
  });
});

describe('screen and room round trip', () => {
  it.each([0, 30, 90, 210, 359])('returns the same room coordinates within 1 mm at rotation %i', (rotation) => {
    const frame = room(rotation);
    for (const [scale, pad] of [[100, 0], [37.5, 24], [210, 56]] as const) {
      for (const [x, y] of [[0, 0], [4, 5], [1.234, 3.987], [2, 2.5], [0.001, 4.999]] as const) {
        const [px, py] = roomToScreen(frame, x, y, scale, pad);
        const [bx, by] = screenToRoom(frame, px, py, scale, pad);
        expect(Math.abs(bx - x)).toBeLessThan(0.001);
        expect(Math.abs(by - y)).toBeLessThan(0.001);
      }
    }
  });

  it('keeps azimuths in [0, 360)', () => {
    expect(mod360(-90)).toBe(270);
    expect(mod360(360)).toBe(0);
    expect(mod360(725)).toBe(5);
  });
});
