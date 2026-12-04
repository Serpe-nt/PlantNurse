// JSON shapes of docs/contracts/web-api.md sections 10.6-10.10 (rooms, placements, outdoor spots).
import type { Wall } from '../geometry/frame';

export type RoomKind = 'indoor' | 'outdoor';
export type WallReflectance = 'light' | 'medium' | 'dark';
export type GlazingPreset = 'single' | 'double' | 'low_e_double' | 'triple' | 'unglazed';
export type ObstructionPreset = 'open_sky' | 'partly_blocked' | 'heavily_blocked';
export type HeightPreset = 'floor' | 'table' | 'sill' | 'shelf' | 'exact';
export type HeightSource = 'entered' | 'preset' | 'default';
export type Railing = 'none' | 'solid' | 'glass' | 'open';
export type PlantStatus = 'healthy' | 'stressed' | 'critical';

export interface PlantRef {
  plant_id: number;
  nickname: string;
  status: PlantStatus;
}

export interface RoomListItem {
  room_id: number;
  name: string;
  kind: RoomKind;
  rotation_deg: number;
  revision: number;
  plant_count: number;
  plants: PlantRef[];
}

export interface RoomsOut {
  rooms: RoomListItem[];
}

export interface ObstructionOut {
  elevations: number[];
  preset: ObstructionPreset | null; // null: a custom profile
}

export interface WindowOut {
  window_id: number;
  wall: Wall;
  offset_m: number;
  width_m: number;
  height_m: number;
  sill_m: number;
  reveal_depth_m: number;
  glazing: GlazingPreset;
  glazed_fraction: number;
  opens_for_airing: boolean;
  obstruction: ObstructionOut;
  overhang_depth_m: number | null;
  overhang_height_m: number | null;
}

export interface PlacedPlant {
  plant: PlantRef;
  x_m: number | null;
  y_m: number | null;
  canopy_height_m: number;
  height_preset: HeightPreset;
  height_source: HeightSource;
  height_is_estimate: boolean;
  canopy_width_m: number | null;
  width_is_estimate: boolean;
  window_id: number | null;
  effective_from: string;
}

export interface RoomOut {
  room_id: number;
  revision: number;
  name: string;
  kind: RoomKind;
  width_m: number;
  depth_m: number;
  height_m: number;
  rotation_deg: number;
  wall_reflectance: WallReflectance;
  slab_above: boolean | null;
  slab_height_m: number | null;
  slab_depth_m: number | null;
  railing: Railing | null;
  railing_height_m: number | null;
  railing_distance_m: number | null;
  windows: WindowOut[];
  plants: PlacedPlant[];
}

export interface ObstructionIn {
  preset?: ObstructionPreset;
  elevations?: number[];
}

export interface WindowIn {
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
  obstruction: ObstructionIn;
  overhang_depth_m: number | null;
  overhang_height_m: number | null;
}

export interface RoomGeometryIn {
  name: string;
  kind: RoomKind;
  width_m: number;
  depth_m: number;
  height_m: number;
  rotation_deg: number;
  wall_reflectance: WallReflectance;
  slab_above: boolean | null;
  slab_height_m: number | null;
  slab_depth_m: number | null;
  railing: Railing | null;
  railing_height_m: number | null;
  railing_distance_m: number | null;
  windows: WindowIn[];
}

export interface RoomSaveIn {
  expected_revision: number;
  room: RoomGeometryIn;
}

export interface PlacementIn {
  plant_id: number;
  x_m: number;
  y_m: number;
  height_preset: HeightPreset | null; // null keeps the plant's height and whether it is an estimate
  canopy_height_m: number | null;
  canopy_width_m: number | null;
}

export interface OutdoorSpotOut {
  plant_id: number;
  room_id: number;
  room_name: string;
  room_revision: number;
  facing_deg: number;
  distance_m: number;
  canopy_height_m: number;
  height_is_estimate: boolean;
  slab_above: boolean;
  slab_height_m: number | null;
  slab_depth_m: number | null;
  railing: Railing;
  railing_height_m: number | null;
  railing_distance_m: number | null;
  shared_with: PlantRef[];
}

export interface OutdoorSpotIn {
  expected_room_revision: number;
  facing_deg: number;
  distance_m: number;
  canopy_height_m: number | null; // null keeps the current height and whether it is an estimate
  slab_above: boolean;
  slab_height_m: number | null;
  slab_depth_m: number | null;
  railing: Railing;
  railing_height_m: number | null;
  railing_distance_m: number | null;
}
