import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  compass8,
  roomToEnu,
  roomToScreen,
  screenSide,
  screenToRoom,
  wallAzimuth,
  windowSpan,
  type Compass8,
  type Point,
  type RoomFrame,
  type ScreenSide,
  type Wall,
  type WindowFrame,
} from './frame';

// The Chief-written fixture, read in place from the contracts folder; never a copy (light-weather.md 2.13).
const FIXTURE_PATH = resolve(process.cwd(), '../docs/contracts/fixtures/room_frame_east_west.json');

interface Expect {
  outward_azimuth_deg: number;
  compass8: Compass8;
  screen_side: ScreenSide;
  outward_normal_enu: Point;
  span_start_xy: Point;
  span_end_xy: Point;
  z_range: [number, number];
  span_start_screen_px: Point;
  span_end_screen_px: Point;
  receiver_enu_m: Point;
  receiver_screen_px: Point;
}
interface FixtureWindow extends WindowFrame {
  id: string;
  receiver: { x_m: number; y_m: number; z_m: number };
  expect: Expect;
}
interface Fixture {
  tolerances: { coordinate_m: number; screen_px: number; azimuth_deg: number };
  screen: { scale_px_per_m: number; pad_px: number };
  cases: Array<{ id: string; room: RoomFrame; windows: FixtureWindow[] }>;
  frame_examples: {
    rotations: Array<{ rotation_deg: number; walls: Record<Wall, [number, Compass8]>; x_axis_enu: Point; y_axis_enu: Point }>;
    compass8_bins: Array<[number, Compass8]>;
    per_wall: {
      room: RoomFrame;
      window: WindowFrame;
      walls: Record<Wall, { start_xy: Point; end_xy: Point; outer_start_xy: Point; outer_end_xy: Point; start_screen_px: Point; end_screen_px: Point; screen_side: ScreenSide }>;
    };
    screen_round_trip_rotations_deg: number[];
  };
}

function load(): Fixture {
  if (!existsSync(FIXTURE_PATH)) {
    throw new Error(
      `The shared fixture is missing: ${FIXTURE_PATH}. It is written by the Chief Lead and is never copied; report it.`,
    );
  }
  return JSON.parse(readFileSync(FIXTURE_PATH, 'utf8')) as Fixture;
}

const closePoint = (actual: Point, expected: Point, tolerance: number): void => {
  expect(Math.abs(actual[0] - expected[0])).toBeLessThanOrEqual(tolerance);
  expect(Math.abs(actual[1] - expected[1])).toBeLessThanOrEqual(tolerance);
};

/** The side of the drawn room a screen point lies on. */
function sideOf(room: RoomFrame, point: Point, scale: number, pad: number): ScreenSide {
  const [px, py] = point;
  const eps = 1e-6;
  if (Math.abs(py - pad) < eps) return 'top';
  if (Math.abs(py - (pad + room.depth_m * scale)) < eps) return 'bottom';
  if (Math.abs(px - pad) < eps) return 'left';
  if (Math.abs(px - (pad + room.width_m * scale)) < eps) return 'right';
  throw new Error(`${String(point)} is not on a wall`);
}

const fixture = load();
const { scale_px_per_m: scale, pad_px: pad } = fixture.screen;

describe('the shared east/west fixture', () => {
  it('names its own path when the file is missing', () => {
    expect(FIXTURE_PATH.endsWith('docs/contracts/fixtures/room_frame_east_west.json')).toBe(true);
    expect(existsSync(FIXTURE_PATH)).toBe(true);
  });

  for (const testCase of fixture.cases) {
    describe(testCase.id, () => {
      for (const win of testCase.windows) {
        const want = win.expect;

        it(`${win.id}: the outward azimuth equals the fixture's`, () => {
          const azimuth = wallAzimuth(testCase.room.rotation_deg, win.wall);
          expect(Math.abs(azimuth - want.outward_azimuth_deg)).toBeLessThanOrEqual(fixture.tolerances.azimuth_deg);
          expect(compass8(azimuth)).toBe(want.compass8);
          const span = windowSpan(testCase.room, win);
          expect(span.outwardAzimuth).toBeCloseTo(want.outward_azimuth_deg, 9);
          expect(span.facing).toBe(want.compass8);
          // the outward normal in ENU: the room-frame normal turned by the rotation
          closePoint(roomToEnu(testCase.room.rotation_deg, ...span.outwardNormal), want.outward_normal_enu, 1e-9);
        });

        it(`${win.id}: is drawn on the ${want.screen_side} side`, () => {
          const span = windowSpan(testCase.room, win);
          const start = roomToScreen(testCase.room, ...span.start, scale, pad);
          const end = roomToScreen(testCase.room, ...span.end, scale, pad);
          expect(screenSide(win.wall)).toBe(want.screen_side);
          expect(sideOf(testCase.room, start, scale, pad)).toBe(want.screen_side);
          expect(sideOf(testCase.room, end, scale, pad)).toBe(want.screen_side);
          closePoint(span.start, want.span_start_xy, fixture.tolerances.coordinate_m);
          closePoint(span.end, want.span_end_xy, fixture.tolerances.coordinate_m);
          closePoint(start, want.span_start_screen_px, fixture.tolerances.screen_px);
          closePoint(end, want.span_end_screen_px, fixture.tolerances.screen_px);
          expect([span.zBottom, span.zTop]).toEqual(want.z_range.map((z) => expect.closeTo(z, 9)));
        });

        it(`${win.id}: room to screen to room returns the same coordinates within 1 mm`, () => {
          const points: Point[] = [
            windowSpan(testCase.room, win).start,
            windowSpan(testCase.room, win).end,
            [win.receiver.x_m, win.receiver.y_m],
          ];
          for (const [x, y] of points) {
            const [px, py] = roomToScreen(testCase.room, x, y, scale, pad);
            const [bx, by] = screenToRoom(testCase.room, px, py, scale, pad);
            expect(Math.abs(bx - x)).toBeLessThan(0.001);
            expect(Math.abs(by - y)).toBeLessThan(0.001);
          }
          const receiver = roomToScreen(testCase.room, win.receiver.x_m, win.receiver.y_m, scale, pad);
          closePoint(receiver, want.receiver_screen_px, fixture.tolerances.screen_px);
          closePoint(roomToEnu(testCase.room.rotation_deg, win.receiver.x_m, win.receiver.y_m), want.receiver_enu_m, 1e-9);
        });
      }
    });
  }

  it('reproduces the per-wall worked example (offset 1.0, width 1.2, 4 m x 5 m)', () => {
    const { room, window, walls } = fixture.frame_examples.per_wall;
    for (const wall of ['A', 'B', 'C', 'D'] as Wall[]) {
      const want = walls[wall];
      const span = windowSpan(room, { ...window, wall });
      closePoint(span.start, want.start_xy, 1e-9);
      closePoint(span.end, want.end_xy, 1e-9);
      closePoint(span.outerStart, want.outer_start_xy, 1e-9);
      closePoint(span.outerEnd, want.outer_end_xy, 1e-9);
      closePoint(roomToScreen(room, ...span.start, 100, 0), want.start_screen_px, 1e-6);
      closePoint(roomToScreen(room, ...span.end, 100, 0), want.end_screen_px, 1e-6);
      expect(screenSide(wall)).toBe(want.screen_side);
    }
  });

  it('reproduces the rotation table and the compass bins', () => {
    for (const row of fixture.frame_examples.rotations) {
      for (const wall of ['A', 'B', 'C', 'D'] as Wall[]) {
        const [azimuth, label] = row.walls[wall];
        expect(wallAzimuth(row.rotation_deg, wall)).toBeCloseTo(azimuth, 9);
        expect(compass8(azimuth)).toBe(label);
      }
      closePoint(roomToEnu(row.rotation_deg, 1, 0), row.x_axis_enu, 1e-9);
      closePoint(roomToEnu(row.rotation_deg, 0, 1), row.y_axis_enu, 1e-9);
    }
    for (const [azimuth, label] of fixture.frame_examples.compass8_bins) expect(compass8(azimuth)).toBe(label);
  });

  it('round-trips screen and room within 1 mm at the fixture rotations', () => {
    const base = fixture.frame_examples.per_wall.room;
    for (const rotation of fixture.frame_examples.screen_round_trip_rotations_deg) {
      const frame = { ...base, rotation_deg: rotation };
      for (const [x, y] of [[0.123, 4.321], [3.999, 0.001], [2, 2.5]] as const) {
        const [px, py] = roomToScreen(frame, x, y, scale, pad);
        const [bx, by] = screenToRoom(frame, px, py, scale, pad);
        expect(Math.abs(bx - x)).toBeLessThan(0.001);
        expect(Math.abs(by - y)).toBeLessThan(0.001);
      }
    }
  });
});
