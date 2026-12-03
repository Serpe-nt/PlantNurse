// Snapping and drag constraints. Pointer positions arrive already in room metres (through
// geometry/frame.ts); these functions only round and clamp.
import { mm, roundMm, wallLength, type RoomFrame, type Wall } from '../geometry/frame';

export const PLANT_SNAP_M = 0.05;
export const WINDOW_SNAP_M = 0.01;

/** The nearest multiple of step, rounded to the millimetre (so 0.15 is 0.15, not 0.15000000000000002). */
export const snap = (value: number, step = PLANT_SNAP_M): number => roundMm(Math.round(value / step) * step);

const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));

/** A plant dragged to a room point: snapped to 5 cm, kept on the floor. */
export function dragPlant(room: Pick<RoomFrame, 'width_m' | 'depth_m'>, x: number, y: number): [number, number] {
  return [clamp(snap(x), 0, room.width_m), clamp(snap(y), 0, room.depth_m)];
}

export interface Span {
  offset_m: number;
  width_m: number;
}

/**
 * A window dragged along its wall: the new offset for a pointer at `along` metres on the wall, grabbed
 * `grab` metres from the window's near edge. It stays inside the wall and cannot pass or overlap a
 * neighbour on the same wall (the neighbours keep their order).
 */
export function dragWindow(
  room: Pick<RoomFrame, 'width_m' | 'depth_m'>,
  wall: Wall,
  self: Span,
  others: readonly Span[],
  along: number,
  grab: number,
): number {
  const length = mm(wallLength(room, wall));
  const width = mm(self.width_m);
  const here = mm(self.offset_m);
  let low = 0;
  let high = length - width;
  for (const other of others) {
    const start = mm(other.offset_m);
    const end = start + mm(other.width_m);
    if (start < here) low = Math.max(low, end);
    else high = Math.min(high, start - width);
  }
  const wanted = mm(snap(along - grab, WINDOW_SNAP_M));
  return clamp(wanted, low, Math.max(low, high)) / 1000;
}
