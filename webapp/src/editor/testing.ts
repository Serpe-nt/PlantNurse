// Test helpers of the editor screens: a room as the server returns it, and a fetch stand-in that answers
// by method and path. Imported by tests only, so it is not in the bundle.
import { vi } from 'vitest';
import type { MeOut } from '../api';
import { jsonResponse } from '../shell/testing';
import type { OutdoorSpotOut, PlacedPlant, RoomOut, WindowOut } from './types';

export const ADMIN: MeOut = {
  member: { member_id: 7, display_name: 'Ada' },
  role: 'admin',
  is_admin: true,
  time_zone: 'Europe/Berlin',
  today: '2026-12-01',
};
export const HELPER: MeOut = { ...ADMIN, member: { member_id: 8, display_name: 'Hal' }, role: 'helper', is_admin: false };

export function windowOut(over: Partial<WindowOut> = {}): WindowOut {
  return {
    window_id: 11,
    wall: 'B',
    offset_m: 1.5,
    width_m: 1,
    height_m: 1.5,
    sill_m: 0.8,
    reveal_depth_m: 0.2,
    glazing: 'double',
    glazed_fraction: 0.75,
    opens_for_airing: false,
    obstruction: { elevations: Array.from({ length: 24 }, () => 0), preset: 'open_sky' },
    overhang_depth_m: null,
    overhang_height_m: null,
    ...over,
  };
}

export function plantOut(id: number, nickname: string, over: Partial<PlacedPlant> = {}): PlacedPlant {
  return {
    plant: { plant_id: id, nickname, status: 'healthy' },
    x_m: 1,
    y_m: 1,
    canopy_height_m: 0.4,
    height_preset: 'floor',
    height_source: 'preset',
    height_is_estimate: false,
    canopy_width_m: 0.3,
    width_is_estimate: true,
    window_id: null,
    effective_from: '2026-12-01T05:00:00Z',
    ...over,
  };
}

/** A 5 x 4 x 2.6 m living room facing north, one window on wall B, two plants. */
export function roomOut(over: Partial<RoomOut> = {}): RoomOut {
  return {
    room_id: 3,
    revision: 2,
    name: 'Living room',
    kind: 'indoor',
    width_m: 5,
    depth_m: 4,
    height_m: 2.6,
    rotation_deg: 0,
    wall_reflectance: 'light',
    slab_above: null,
    slab_height_m: null,
    slab_depth_m: null,
    railing: null,
    railing_height_m: null,
    railing_distance_m: null,
    windows: [windowOut()],
    plants: [plantOut(21, 'Monstera'), plantOut(22, 'Orchid', { x_m: 3, y_m: 2, height_preset: 'sill', canopy_height_m: 1 })],
    ...over,
  };
}

export function spotOut(over: Partial<OutdoorSpotOut> = {}): OutdoorSpotOut {
  return {
    plant_id: 31,
    room_id: 5,
    room_name: 'Balcony',
    room_revision: 4,
    facing_deg: 270,
    distance_m: 0.5,
    canopy_height_m: 0.4,
    height_is_estimate: false,
    slab_above: true,
    slab_height_m: 2.5,
    slab_depth_m: 1.5,
    railing: 'glass',
    railing_height_m: 1,
    railing_distance_m: 1.5,
    shared_with: [{ plant_id: 32, nickname: 'Rosemary', status: 'healthy' }],
    ...over,
  };
}

export interface Call {
  method: string;
  path: string;
  body: unknown;
}
export type Answer = { status?: number; body: unknown } | ((call: Call) => { status?: number; body: unknown });

/** Answer fetch by "METHOD /path"; every call is recorded. An unknown route is a failure, not a hang. */
export function installServer(answers: Record<string, Answer>): { calls: Call[] } {
  const calls: Call[] = [];
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const call: Call = {
      method: init?.method ?? 'GET',
      path: String(input),
      body: typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : null,
    };
    calls.push(call);
    const answer = answers[`${call.method} ${call.path}`];
    if (!answer) return jsonResponse(404, { error: 'not_found', entity: 'route', id: null });
    const { status = 200, body } = typeof answer === 'function' ? answer(call) : answer;
    return jsonResponse(status, body);
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls };
}
