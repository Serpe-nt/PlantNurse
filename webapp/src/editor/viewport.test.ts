import { describe, expect, it } from 'vitest';
import { canUndo, commit, start, undo } from './history';
import { IDENTITY, MAX_ZOOM, MIN_ZOOM, pan, pinch, toDrawing, zoomAt } from './viewport';

describe('pinch and pan', () => {
  it('scales by the ratio of the finger distances', () => {
    const view = pinch(IDENTITY, [{ x: 100, y: 100 }, { x: 200, y: 100 }], [{ x: 50, y: 100 }, { x: 250, y: 100 }]);
    expect(view.zoom).toBeCloseTo(2, 9);
  });

  it('keeps the drawing point under the midpoint of the fingers', () => {
    const from = [{ x: 100, y: 100 }, { x: 200, y: 100 }] as const;
    const to = [{ x: 50, y: 160 }, { x: 250, y: 160 }] as const;
    const view = pinch(IDENTITY, from, to);
    const under = toDrawing(IDENTITY, { x: 150, y: 100 }); // the point under the first midpoint
    const now = toDrawing(view, { x: 150, y: 160 }); // is under the second midpoint
    expect(now.x).toBeCloseTo(under.x, 9);
    expect(now.y).toBeCloseTo(under.y, 9);
  });

  it('two fingers moving together pan without scaling', () => {
    const view = pinch(IDENTITY, [{ x: 10, y: 10 }, { x: 110, y: 10 }], [{ x: 40, y: 30 }, { x: 140, y: 30 }]);
    expect(view).toEqual({ zoom: 1, x: 30, y: 20 });
  });

  it('limits the zoom and ignores two fingers on one spot', () => {
    expect(pinch(IDENTITY, [{ x: 0, y: 0 }, { x: 1, y: 0 }], [{ x: 0, y: 0 }, { x: 1000, y: 0 }]).zoom).toBe(MAX_ZOOM);
    expect(pinch(IDENTITY, [{ x: 0, y: 0 }, { x: 100, y: 0 }], [{ x: 0, y: 0 }, { x: 1, y: 0 }]).zoom).toBe(MIN_ZOOM);
    expect(pinch(IDENTITY, [{ x: 5, y: 5 }, { x: 5, y: 5 }], [{ x: 0, y: 0 }, { x: 50, y: 0 }])).toEqual(IDENTITY);
  });

  it('pans by the pointer movement and zooms around a point', () => {
    expect(pan({ zoom: 2, x: 5, y: 5 }, { x: 10, y: 10 }, { x: 25, y: 0 })).toEqual({ zoom: 2, x: 20, y: -5 });
    const zoomed = zoomAt(IDENTITY, { x: 100, y: 50 }, 2);
    expect(toDrawing(zoomed, { x: 100, y: 50 })).toEqual({ x: 100, y: 50 });
  });
});

describe('undo', () => {
  it('steps back one change at a time', () => {
    let h = start('a');
    expect(canUndo(h)).toBe(false);
    h = commit(h, 'b');
    h = commit(h, 'c');
    expect(undo(h).present).toBe('b');
    expect(undo(undo(h)).present).toBe('a');
    expect(undo(undo(undo(h))).present).toBe('a');
  });

  it('folds a run of changes with one tag into one step', () => {
    let h = start(0);
    for (const n of [1, 2, 3]) h = commit(h, n, 'window:offset');
    h = commit(h, 4, 'window:width');
    expect(h.past).toEqual([0, 3]);
    expect(undo(h).present).toBe(3);
  });
});
