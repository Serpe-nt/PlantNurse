// The editor's working copy of a room and its conversions to and from the API shapes.
import { mm, roundMm, wallLength, runsAlongX, type RoomFrame, type Wall } from '../geometry/frame';
import type {
  GlazingPreset,
  HeightPreset,
  HeightSource,
  ObstructionPreset,
  PlacedPlant,
  PlacementIn,
  PlantStatus,
  RoomKind,
  RoomOut,
  RoomSaveIn,
  WallReflectance,
  WindowIn,
  WindowOut,
} from './types';

export interface WindowDraft {
  key: string; // local identity: new windows have no window_id yet
  window_id: number | null;
  wall: Wall;
  offset_m: number;
  width_m: number;
  height_m: number;
  sill_m: number;
  reveal_depth_m: number;
  glazing: GlazingPreset;
  glazed_fraction: number;
  opens_for_airing: boolean;
  obstruction: { preset: ObstructionPreset | null; elevations: number[] };
  overhang: { depth_m: number; height_m: number } | null;
}

export interface PlantDraft {
  plant_id: number;
  nickname: string;
  status: PlantStatus;
  x_m: number | null;
  y_m: number | null;
  height_preset: HeightPreset;
  canopy_height_m: number;
  height_source: HeightSource;
  height_is_estimate: boolean;
  canopy_width_m: number | null;
  width_is_estimate: boolean;
}

export interface RoomDraft extends RoomFrame {
  name: string;
  kind: RoomKind;
  wall_reflectance: WallReflectance;
  windows: WindowDraft[];
  plants: PlantDraft[];
}

export const WINDOW_DEFAULTS = {
  width_m: 1,
  height_m: 1.2,
  sill_m: 0.9,
  reveal_depth_m: 0.2,
  glazing: 'double',
  glazed_fraction: 0.75,
  opens_for_airing: false,
} as const;

let counter = 0;
export const newKey = (): string => `k${Date.now().toString(36)}${(counter += 1)}`;

const windowOf = (w: WindowOut): WindowDraft => ({
  key: `w${w.window_id}`,
  window_id: w.window_id,
  wall: w.wall,
  offset_m: w.offset_m,
  width_m: w.width_m,
  height_m: w.height_m,
  sill_m: w.sill_m,
  reveal_depth_m: w.reveal_depth_m,
  glazing: w.glazing,
  glazed_fraction: w.glazed_fraction,
  opens_for_airing: w.opens_for_airing,
  obstruction: { preset: w.obstruction.preset, elevations: [...w.obstruction.elevations] },
  overhang:
    w.overhang_depth_m !== null && w.overhang_height_m !== null
      ? { depth_m: w.overhang_depth_m, height_m: w.overhang_height_m }
      : null,
});

const plantOf = (p: PlacedPlant): PlantDraft => ({
  plant_id: p.plant.plant_id,
  nickname: p.plant.nickname,
  status: p.plant.status,
  x_m: p.x_m,
  y_m: p.y_m,
  height_preset: p.height_preset,
  canopy_height_m: p.canopy_height_m,
  height_source: p.height_source,
  height_is_estimate: p.height_is_estimate,
  canopy_width_m: p.canopy_width_m,
  width_is_estimate: p.width_is_estimate,
});

export function draftOf(room: RoomOut): RoomDraft {
  return {
    name: room.name,
    kind: room.kind,
    width_m: room.width_m,
    depth_m: room.depth_m,
    height_m: room.height_m,
    rotation_deg: room.rotation_deg,
    wall_reflectance: room.wall_reflectance,
    windows: room.windows.map(windowOf),
    plants: room.plants.map(plantOf),
  };
}

function windowIn(w: WindowDraft): WindowIn {
  return {
    window_id: w.window_id,
    wall: w.wall,
    offset_m: roundMm(w.offset_m),
    width_m: roundMm(w.width_m),
    height_m: roundMm(w.height_m),
    sill_m: roundMm(w.sill_m),
    reveal_depth_m: roundMm(w.reveal_depth_m),
    glazing: w.glazing,
    glazed_fraction: w.glazed_fraction,
    opens_for_airing: w.opens_for_airing,
    // A preset is sent as the preset, so the server expands it again for a new rotation.
    obstruction: w.obstruction.preset ? { preset: w.obstruction.preset } : { elevations: w.obstruction.elevations },
    overhang_depth_m: w.overhang ? roundMm(w.overhang.depth_m) : null,
    overhang_height_m: w.overhang ? roundMm(w.overhang.height_m) : null,
  };
}

export function saveBody(draft: RoomDraft, expectedRevision: number): RoomSaveIn {
  return {
    expected_revision: expectedRevision,
    room: {
      name: draft.name.trim(),
      kind: draft.kind,
      width_m: roundMm(draft.width_m),
      depth_m: roundMm(draft.depth_m),
      height_m: roundMm(draft.height_m),
      rotation_deg: draft.rotation_deg,
      wall_reflectance: draft.wall_reflectance,
      slab_above: null,
      slab_height_m: null,
      slab_depth_m: null,
      railing: null,
      railing_height_m: null,
      railing_distance_m: null,
      windows: draft.windows.map(windowIn),
    },
  };
}

/** The room geometry and windows differ from what the server has (placements are separate). */
export function geometryChanged(draft: RoomDraft, base: RoomOut): boolean {
  return JSON.stringify(saveBody(draft, 0)) !== JSON.stringify(saveBody(draftOf(base), 0));
}

// The height as the member chose it. Picking or typing a height clears height_is_estimate, so a plain move
// leaves this unchanged and a re-picked preset does not.
const heightKey = (p: PlantDraft): unknown[] => [
  p.height_preset,
  p.height_preset === 'exact' ? roundMm(p.canopy_height_m) : null,
  p.height_is_estimate,
];

const placementKey = (p: PlantDraft): string =>
  JSON.stringify([
    p.x_m === null ? null : roundMm(p.x_m),
    p.y_m === null ? null : roundMm(p.y_m),
    heightKey(p),
    p.width_is_estimate ? null : p.canopy_width_m === null ? null : roundMm(p.canopy_width_m),
  ]);

/** The plants whose position, height or width differ from the server's, as placement entries. */
export function placementsChanged(draft: RoomDraft, base: RoomOut): PlacementIn[] {
  const before = new Map(base.plants.map((p) => [p.plant.plant_id, plantOf(p)]));
  const out: PlacementIn[] = [];
  for (const p of draft.plants) {
    const was = before.get(p.plant_id);
    if (p.x_m === null || p.y_m === null || (was && placementKey(was) === placementKey(p))) continue;
    // A plain move sends no height, so the server keeps it and an estimate stays an estimate.
    const heightChanged = !was || JSON.stringify(heightKey(was)) !== JSON.stringify(heightKey(p));
    out.push({
      plant_id: p.plant_id,
      x_m: roundMm(p.x_m),
      y_m: roundMm(p.y_m),
      height_preset: heightChanged ? p.height_preset : null,
      canopy_height_m: heightChanged && p.height_preset === 'exact' ? roundMm(p.canopy_height_m) : null,
      canopy_width_m: p.width_is_estimate || p.canopy_width_m === null ? null : roundMm(p.canopy_width_m),
    });
  }
  return out;
}

export const isDirty = (draft: RoomDraft, base: RoomOut): boolean =>
  geometryChanged(draft, base) || placementsChanged(draft, base).length > 0;

const DIMENSIONS = ['width_m', 'depth_m', 'height_m'] as const;
const dimensionsGrow = (draft: RoomDraft, base: RoomOut): boolean => DIMENSIONS.some((k) => mm(draft[k]) > mm(base[k]));
const dimensionsShrink = (draft: RoomDraft, base: RoomOut): boolean => DIMENSIONS.some((k) => mm(draft[k]) < mm(base[k]));

/**
 * Save the placements first when the room only gets smaller (its plants then stay inside the old, larger
 * room), else the room first (plants moved into new floor need the new floor to exist). An edit that grows
 * one dimension and shrinks another fits neither order: see mixedResize.
 */
export function placementsFirst(draft: RoomDraft, base: RoomOut): boolean {
  return dimensionsShrink(draft, base) && !dimensionsGrow(draft, base);
}

/** The edit grows one dimension and shrinks another, so it is saved room (grown), placements, room (final). */
export const mixedResize = (draft: RoomDraft, base: RoomOut): boolean => dimensionsGrow(draft, base) && dimensionsShrink(draft, base);

/** The draft with every dimension at least as large as the stored one: the room's first step of a mixed resize. */
export function grownOnly(draft: RoomDraft, base: RoomOut): RoomDraft {
  return {
    ...draft,
    width_m: Math.max(draft.width_m, base.width_m),
    depth_m: Math.max(draft.depth_m, base.depth_m),
    height_m: Math.max(draft.height_m, base.height_m),
  };
}

/** What rebase needs of the copy the edits started from: its window ids, and its plants when they are known. */
export interface RoomOrigin {
  windows: readonly { window_id: number }[];
  plants?: RoomOut['plants'];
}

/**
 * Keep the edits on top of a newer server copy: windows the server dropped become new ones, and windows another
 * writer added since `was` (the copy the edits started from) are kept, since a save deletes every window it omits.
 * A new window the server already holds at its wall and offset (a save whose reply was lost) is that window, not
 * another writer's. A plant keeps this member's position only when this member moved it since `was`; any other
 * plant takes the server's, so a move by someone else is not undone.
 */
export function rebase(draft: RoomDraft, current: RoomOut, was?: RoomOrigin): RoomDraft {
  const own = adoptIds(draft, current);
  const known = new Set(current.windows.map((w) => w.window_id));
  const mineIds = new Set(own.windows.map((w) => w.window_id));
  const wasIds = new Set((was?.windows ?? current.windows).map((w) => w.window_id));
  const added = current.windows.filter((w) => !mineIds.has(w.window_id) && !wasIds.has(w.window_id)).map(windowOf);
  const mine = new Map(own.plants.map((p) => [p.plant_id, p]));
  const before = new Map((was?.plants ?? current.plants).map((p) => [p.plant.plant_id, plantOf(p)]));
  return {
    ...own,
    windows: [...own.windows.map((w) => (w.window_id !== null && !known.has(w.window_id) ? { ...w, window_id: null } : w)), ...added],
    plants: current.plants.map((p) => {
      const kept = mine.get(p.plant.plant_id);
      const origin = before.get(p.plant.plant_id);
      const moved = kept !== undefined && (origin === undefined || placementKey(origin) !== placementKey(kept));
      return kept && moved ? { ...plantOf(p), ...positionOf(kept) } : plantOf(p);
    }),
  };
}

/**
 * After a partly done save: the windows the server created take its ids, so a retry keeps them instead of
 * sending them as new (a save deletes every window it omits). A new window is matched by wall and offset.
 */
export function adoptIds(draft: RoomDraft, saved: RoomOut): RoomDraft {
  return {
    ...draft,
    windows: draft.windows.map((w) => {
      if (w.window_id !== null) return w;
      const made = saved.windows.find((s) => s.wall === w.wall && mm(s.offset_m) === mm(w.offset_m));
      return made ? { ...w, window_id: made.window_id } : w;
    }),
  };
}

const positionOf = (p: PlantDraft): Partial<PlantDraft> => ({
  x_m: p.x_m,
  y_m: p.y_m,
  height_preset: p.height_preset,
  canopy_height_m: p.canopy_height_m,
  canopy_width_m: p.canopy_width_m,
  width_is_estimate: p.width_is_estimate,
  height_is_estimate: p.height_is_estimate,
  height_source: p.height_source,
});

/** The first offset along a wall where a window of this width fits between its neighbours, or null. */
export function freeOffset(room: RoomFrame, windows: readonly WindowDraft[], wall: Wall, width: number): number | null {
  const length = mm(wallLength(room, wall));
  const spans = windows.filter((w) => w.wall === wall).map((w) => [mm(w.offset_m), mm(w.offset_m) + mm(w.width_m)] as const);
  const w = mm(width);
  // The 50 mm grid plus every neighbour's end, since windows snap to 10 mm and a gap can lie between grid points.
  const starts = [...spans.map(([, b]) => b), ...Array.from({ length: Math.floor(length / 50) + 1 }, (_, i) => i * 50)].sort((a, b) => a - b);
  for (const start of starts) {
    if (start + w <= length && spans.every(([a, b]) => start >= b || start + w <= a)) return start / 1000;
  }
  return null;
}

/** A new window of the contract's defaults, in the first free place on the wall, or null when full. */
export function newWindow(room: RoomFrame, windows: readonly WindowDraft[], wall: Wall): WindowDraft | null {
  const width = Math.min(WINDOW_DEFAULTS.width_m, wallLength(room, wall));
  const offset = freeOffset(room, windows, wall, width);
  if (offset === null) return null;
  const sill = Math.min(WINDOW_DEFAULTS.sill_m, Math.max(0, room.height_m - 0.3));
  return {
    key: newKey(),
    window_id: null,
    wall,
    offset_m: offset,
    width_m: width,
    height_m: Math.min(WINDOW_DEFAULTS.height_m, roundMm(room.height_m - sill)),
    sill_m: sill,
    reveal_depth_m: WINDOW_DEFAULTS.reveal_depth_m,
    glazing: WINDOW_DEFAULTS.glazing,
    glazed_fraction: WINDOW_DEFAULTS.glazed_fraction,
    opens_for_airing: WINDOW_DEFAULTS.opens_for_airing,
    obstruction: { preset: 'open_sky', elevations: Array.from({ length: 24 }, () => 0) },
    overhang: null,
  };
}

/** The coordinate a window slides along on its wall: x on A and C, y on B and D. */
export const alongWall = (wall: Wall): 'x' | 'y' => (runsAlongX(wall) ? 'x' : 'y');
