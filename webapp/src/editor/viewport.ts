// Pan and zoom of the editor canvas: a view is a scale and a translation applied to the drawing.
export interface View {
  zoom: number;
  x: number; // translation in canvas pixels
  y: number;
}
export interface Pointer {
  x: number;
  y: number;
}

export const MIN_ZOOM = 0.6;
export const MAX_ZOOM = 8;
export const IDENTITY: View = { zoom: 1, x: 0, y: 0 };

const clampZoom = (zoom: number): number => Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, zoom));
const distance = (a: Pointer, b: Pointer): number => Math.hypot(a.x - b.x, a.y - b.y);
const middle = (a: Pointer, b: Pointer): Pointer => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });

/** One finger (or the mouse) dragging the background moves the drawing with it. */
export function pan(start: View, from: Pointer, to: Pointer): View {
  return { ...start, x: start.x + to.x - from.x, y: start.y + to.y - from.y };
}

/** Zoom around a canvas point: the drawing point under it stays under it. */
export function zoomAt(view: View, around: Pointer, zoom: number): View {
  const next = clampZoom(zoom);
  const k = next / view.zoom;
  return { zoom: next, x: around.x - (around.x - view.x) * k, y: around.y - (around.y - view.y) * k };
}

/**
 * Two fingers: the scale follows the distance between them, and the drawing point that was under their
 * midpoint at the start stays under the midpoint now (so moving both fingers pans).
 */
export function pinch(start: View, from: readonly [Pointer, Pointer], to: readonly [Pointer, Pointer]): View {
  const before = distance(from[0], from[1]);
  if (before === 0) return start;
  const anchored = zoomAt(start, middle(from[0], from[1]), start.zoom * (distance(to[0], to[1]) / before));
  const a = middle(from[0], from[1]);
  const b = middle(to[0], to[1]);
  return { ...anchored, x: anchored.x + b.x - a.x, y: anchored.y + b.y - a.y };
}

/** The point of the drawing under a canvas point. */
export const toDrawing = (view: View, p: Pointer): Pointer => ({ x: (p.x - view.x) / view.zoom, y: (p.y - view.y) / view.zoom });
