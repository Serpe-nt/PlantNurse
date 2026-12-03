import { describe, expect, it } from 'vitest';
import { dragPlant, dragWindow, snap } from './snap';

const room = { width_m: 4, depth_m: 5 };

describe('snapping', () => {
  it('snaps plants to 5 cm', () => {
    expect(snap(1.02)).toBe(1);
    expect(snap(1.03)).toBe(1.05);
    expect(snap(0.1 + 0.2)).toBe(0.3);
    expect(dragPlant(room, 1.234, 3.987)).toEqual([1.25, 4]);
  });

  it('keeps a dragged plant on the floor', () => {
    expect(dragPlant(room, -1, 9)).toEqual([0, 5]);
    expect(dragPlant(room, 4.2, -0.3)).toEqual([4, 0]);
  });
});

describe('dragging a window along its wall', () => {
  const self = { offset_m: 1, width_m: 1.2 };

  it('follows the pointer, minus where the window was grabbed, to the centimetre', () => {
    expect(dragWindow(room, 'A', self, [], 2.0, 0.3)).toBe(1.7);
    expect(dragWindow(room, 'A', self, [], 2.004, 0.3)).toBe(1.7);
  });

  it('stays inside the wall at both ends (wall A is 4 m, wall B is 5 m)', () => {
    expect(dragWindow(room, 'A', self, [], -3, 0)).toBe(0);
    expect(dragWindow(room, 'A', self, [], 9, 0)).toBe(2.8);
    expect(dragWindow(room, 'B', self, [], 9, 0)).toBe(3.8);
  });

  it('stops against a neighbour on either side instead of overlapping or passing it', () => {
    const left = { offset_m: 0.2, width_m: 0.6 }; // ends at 0.8
    const right = { offset_m: 3, width_m: 0.5 }; // starts at 3.0
    expect(dragWindow(room, 'C', self, [left, right], -1, 0)).toBe(0.8);
    expect(dragWindow(room, 'C', self, [left, right], 3.9, 0)).toBe(1.8); // 3.0 - 1.2
    expect(dragWindow(room, 'C', self, [left, right], 1.5, 0)).toBe(1.5);
  });
});
