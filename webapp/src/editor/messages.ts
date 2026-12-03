// Plain-language text for validation errors, from the field and reason codes of web-api.md section 7.
import type { FitError } from '../geometry/frame';
import { ApiError } from '../api/client';

const REASONS: Record<string, string> = {
  exceeds_wall: 'runs past the end of its wall',
  exceeds_ceiling: 'is higher than the room',
  overlaps_window: 'overlaps another window on the same wall',
  outside_floor: 'is outside the floor',
  not_positive: 'must be more than zero',
  greater_than: 'must be more than zero',
  negative: 'cannot be negative',
  greater_than_equal: 'cannot be negative',
  out_of_range: 'is out of range',
  less_than: 'is too large',
  less_than_equal: 'is too large',
  windows_outdoor: 'are not possible on an outdoor spot',
  kind_changed: 'cannot change between indoor and outdoor',
  exact_height_required: 'needs a value',
  outdoor_fields_required: 'is needed for an outdoor spot',
  empty: 'cannot be empty',
  string_too_short: 'cannot be empty',
  string_too_long: 'is too long',
  unknown_window: 'was removed by someone else',
};

const FIELDS: Record<string, string> = {
  offset_m: 'offset',
  width_m: 'width',
  depth_m: 'depth',
  height_m: 'height',
  sill_m: 'sill height',
  reveal_depth_m: 'reveal depth',
  glazed_fraction: 'glass share',
  rotation_deg: 'rotation',
  canopy_height_m: 'canopy height',
  canopy_width_m: 'canopy width',
  x_m: 'x',
  y_m: 'y',
  distance_m: 'distance from the wall',
  facing_deg: 'facing',
  name: 'name',
  overhang_depth_m: 'overhang depth',
  overhang_height_m: 'overhang height',
  slab_height_m: 'slab height',
  slab_depth_m: 'slab depth',
  railing_height_m: 'railing height',
  railing_distance_m: 'railing distance',
};

/** "room.windows.1.offset_m" is "Window 2, offset". */
export function humanField(field: string): string {
  const parts = field.split('.');
  const window = parts[0] === 'room' ? parts.slice(1) : parts;
  const last = FIELDS[window[window.length - 1] ?? ''] ?? window[window.length - 1] ?? field;
  if (window[0] === 'windows' && window[1] !== undefined) return `Window ${Number(window[1]) + 1}, ${last}`;
  if (window[0] === 'placements' && window[1] !== undefined) return `Plant ${Number(window[1]) + 1}, ${last}`;
  return last.charAt(0).toUpperCase() + last.slice(1);
}

export const reasonText = (reason: string): string => REASONS[reason] ?? 'is not valid';

export function fitMessage(error: FitError): string {
  const field = FIELDS[error.field] ?? error.field;
  return `Window ${error.index + 1}, ${field} ${reasonText(error.reason)}.`;
}

/** A 422 body {field, reason} as a sentence; anything else as the client's message. */
export function validationMessage(error: unknown): string | null {
  if (!(error instanceof ApiError) || error.kind !== 'validation') return null;
  const body = error.body as { field?: unknown; reason?: unknown } | null;
  if (typeof body?.field !== 'string' || typeof body.reason !== 'string') return error.message;
  return `${humanField(body.field)} ${reasonText(body.reason)}.`;
}
