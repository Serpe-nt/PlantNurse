// The room frame (docs/contracts/light-weather.md section 2). The ONLY module that converts coordinates:
// room metres <-> compass/ENU <-> screen pixels. Nothing else in the app does that arithmetic.
//
// Room: width W along +x, depth D along +y, height H; origin at the floor corner where walls C and D meet.
// Rotation r is the compass azimuth of +y; +x is +y turned 90 degrees clockwise seen from above.
// Walls are named by outward normal: A y=D (r), B x=W (r+90), C y=0 (r+180), D x=0 (r+270).
// Screen y runs down; the room is drawn unrotated, wall A at the top and wall B on the right.

import { t, type Key } from '../i18n';

export type Wall = 'A' | 'B' | 'C' | 'D';
export type Compass8 = 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w' | 'nw';
export type ScreenSide = 'top' | 'right' | 'bottom' | 'left';
export type Point = readonly [number, number];

export const WALLS: readonly Wall[] = ['A', 'B', 'C', 'D'];
export const POINTS: readonly Compass8[] = ['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw'];
export const WALL_OFFSET_DEG: Readonly<Record<Wall, number>> = { A: 0, B: 90, C: 180, D: 270 };
export const SCREEN_SIDE: Readonly<Record<Wall, ScreenSide>> = { A: 'top', B: 'right', C: 'bottom', D: 'left' };

export interface RoomFrame {
  width_m: number;
  depth_m: number;
  height_m: number;
  rotation_deg: number;
}

export interface WindowFrame {
  wall: Wall;
  offset_m: number;
  width_m: number;
  height_m: number;
  sill_m: number;
  reveal_depth_m?: number;
}

export interface WindowSpan {
  start: Point; // inner face at the offset, room (x, y)
  end: Point; // inner face at offset + width
  outerStart: Point; // outer face, same order
  outerEnd: Point;
  zBottom: number;
  zTop: number;
  outwardNormal: Point; // room frame
  outwardAzimuth: number;
  facing: Compass8;
}

const RAD = Math.PI / 180;
export const DEFAULT_REVEAL_M = 0.2;

export const mod360 = (degrees: number): number => ((degrees % 360) + 360) % 360;
/** Integer millimetres: every comparison of lengths is made on these (light-weather.md 2.11). */
/** Whole millimetres, a half going to the even one: the server's Python round(), so both sides agree on a fit. */
export const mm = (metres: number): number => {
  const x = metres * 1000;
  const floor = Math.floor(x);
  return x - floor === 0.5 ? (floor % 2 === 0 ? floor : floor + 1) : Math.round(x);
};

/** A typed rotation, to 0.01 degree as the server reads it, then kept inside [0, 360). */
export const roundRotation = (degrees: number): number => {
  const r = (Math.round(degrees * 100) / 100) % 360; // not mod360: its +360 would leave float noise in 359.7
  return (r < 0 ? r + 360 : r) + 0; // + 0 turns -0 into 0
};
/** A length rounded to the millimetre, as a number of metres. */
export const roundMm = (metres: number): number => mm(metres) / 1000;

export function wallAzimuth(rotationDeg: number, wall: Wall): number {
  return mod360(rotationDeg + WALL_OFFSET_DEG[wall]);
}

/** The 45-degree bin of an azimuth: 22.5 is ne, 337.5 is n, 359.9 is n. */
export function compass8(azimuthDeg: number): Compass8 {
  return POINTS[Math.floor((mod360(azimuthDeg) + 22.5) / 45) % 8] as Compass8;
}

/** "E" for display, or "E 90°" with the azimuth. */
export function compassText(azimuthDeg: number, withDegrees = true): string {
  const label = t(`compass.${compass8(azimuthDeg)}` as Key);
  return withDegrees ? `${label} ${Math.round(mod360(azimuthDeg)) % 360}°` : label;
}

/** "B · E 90°": a wall or window with the compass direction it faces. */
export function wallLabel(rotationDeg: number, wall: Wall): string {
  return `${wall} · ${compassText(wallAzimuth(rotationDeg, wall))}`;
}

export function wallLength(room: Pick<RoomFrame, 'width_m' | 'depth_m'>, wall: Wall): number {
  return wall === 'A' || wall === 'C' ? room.width_m : room.depth_m;
}

const NORMALS: Readonly<Record<Wall, Point>> = { A: [0, 1], B: [1, 0], C: [0, -1], D: [-1, 0] };
export const outwardNormal = (wall: Wall): Point => NORMALS[wall];

/** True for the walls whose windows run along x (A and C), false for those that run along y (B and D). */
export const runsAlongX = (wall: Wall): boolean => wall === 'A' || wall === 'C';

/** Room frame to East-North-Up (E, N). */
export function roomToEnu(rotationDeg: number, x: number, y: number): Point {
  const r = rotationDeg * RAD;
  return [x * Math.cos(r) + y * Math.sin(r), -x * Math.sin(r) + y * Math.cos(r)];
}

export function enuToRoom(rotationDeg: number, east: number, north: number): Point {
  const r = rotationDeg * RAD;
  return [east * Math.cos(r) - north * Math.sin(r), east * Math.sin(r) + north * Math.cos(r)];
}

/** Compass azimuth of a room-frame horizontal vector. */
export function vectorAzimuth(rotationDeg: number, vx: number, vy: number): number {
  return mod360(rotationDeg + Math.atan2(vx, vy) / RAD);
}

/** The window's faces in room coordinates (no validation; see checkWindows). */
export function windowSpan(room: RoomFrame, win: WindowFrame): WindowSpan {
  const reveal = win.reveal_depth_m ?? DEFAULT_REVEAL_M;
  const a = win.offset_m;
  const b = win.offset_m + win.width_m;
  const [nx, ny] = outwardNormal(win.wall);
  const line = win.wall === 'A' ? room.depth_m : win.wall === 'B' ? room.width_m : 0;
  const at = (t: number, push: number): Point =>
    runsAlongX(win.wall) ? [t, line + ny * push] : [line + nx * push, t];
  const azimuth = wallAzimuth(room.rotation_deg, win.wall);
  return {
    start: at(a, 0),
    end: at(b, 0),
    outerStart: at(a, reveal),
    outerEnd: at(b, reveal),
    zBottom: win.sill_m,
    zTop: win.sill_m + win.height_m,
    outwardNormal: [nx, ny],
    outwardAzimuth: azimuth,
    facing: compass8(azimuth),
  };
}

/** Screen position: px = pad + x * s, py = pad + (D - y) * s. */
export function roomToScreen(room: Pick<RoomFrame, 'depth_m'>, x: number, y: number, scale: number, pad = 0): Point {
  return [pad + x * scale, pad + (room.depth_m - y) * scale];
}

/** The exact inverse of roomToScreen: x = (px - pad) / s, y = D - (py - pad) / s. */
export function screenToRoom(room: Pick<RoomFrame, 'depth_m'>, px: number, py: number, scale: number, pad = 0): Point {
  return [(px - pad) / scale, room.depth_m - (py - pad) / scale];
}

const INWARD_ON_SCREEN: Readonly<Record<Wall, Point>> = { A: [0, 1], B: [-1, 0], C: [0, -1], D: [1, 0] };
/** The screen direction (x right, y down) that points from a wall into the drawn room. */
export const inwardOnScreen = (wall: Wall): Point => INWARD_ON_SCREEN[wall];

/** Which side of the drawn room a wall is on. */
export const screenSide = (wall: Wall): ScreenSide => SCREEN_SIDE[wall];

/** Degrees clockwise from screen-up at which a compass direction points (a - r). */
export const bearingOnScreen = (rotationDeg: number, azimuthDeg: number): number => mod360(azimuthDeg - rotationDeg);

/** SVG rotation (clockwise degrees) of the north arrow: r degrees counter-clockwise from up. */
export const northArrowRotation = (rotationDeg: number): number => -mod360(rotationDeg);

/** The compass azimuth of a drag on a compass dial: dx right and dy down from its centre, north up. */
export function dialAzimuth(dx: number, dy: number): number {
  return mod360(Math.atan2(dx, -dy) / RAD);
}

// -- the fit rule (light-weather.md 2.11, for windows) ------------------------------------------

export type FitReason = 'not_positive' | 'negative' | 'exceeds_wall' | 'exceeds_ceiling' | 'out_of_range' | 'overlaps_window';

export interface FitError {
  index: number;
  field: 'offset_m' | 'width_m' | 'height_m' | 'sill_m' | 'reveal_depth_m';
  reason: FitReason;
}

/** The first way a window fails to fit its wall or the ceiling, or null. Lengths compare in whole mm. */
export function windowFitError(room: RoomFrame, win: WindowFrame, index = 0): FitError | null {
  const fail = (field: FitError['field'], reason: FitReason): FitError => ({ index, field, reason });
  if (mm(win.width_m) <= 0) return fail('width_m', 'not_positive');
  if (mm(win.height_m) <= 0) return fail('height_m', 'not_positive');
  if (mm(win.offset_m) < 0) return fail('offset_m', 'negative');
  if (mm(win.offset_m) + mm(win.width_m) > mm(wallLength(room, win.wall))) return fail('offset_m', 'exceeds_wall');
  if (mm(win.sill_m) < 0) return fail('sill_m', 'negative');
  if (mm(win.sill_m) + mm(win.height_m) > mm(room.height_m)) return fail('height_m', 'exceeds_ceiling');
  const reveal = mm(win.reveal_depth_m ?? DEFAULT_REVEAL_M);
  if (reveal < 0 || reveal > 1000) return fail('reveal_depth_m', 'out_of_range');
  return null;
}

/** The first problem among all windows, in the contract's order: each window, then overlaps. */
export function checkWindows(room: RoomFrame, windows: readonly WindowFrame[]): FitError | null {
  for (const [i, win] of windows.entries()) {
    const error = windowFitError(room, win, i);
    if (error) return error;
  }
  for (const [j, later] of windows.entries()) {
    for (const earlier of windows.slice(0, j)) {
      const o1 = mm(earlier.offset_m);
      const o2 = mm(later.offset_m);
      if (earlier.wall === later.wall && o1 < o2 + mm(later.width_m) && o2 < o1 + mm(earlier.width_m)) {
        return { index: j, field: 'offset_m', reason: 'overlaps_window' };
      }
    }
  }
  return null;
}
