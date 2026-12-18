import { afterEach, describe, expect, it, vi } from 'vitest';
import { draftOf, placementsChanged, rebase, type RoomDraft } from './model';
import { saveEdits } from './save';
import { installServer, plantOut, roomOut, windowOut } from './testing';
import type { PlacementIn, RoomOut, WindowIn } from './types';

afterEach(() => vi.unstubAllGlobals());

const outside = (x: number, y: number, w: number, d: number): boolean => x < 0 || y < 0 || x > w || y > d;

// A server that checks as web-api.md 10.8 and 10.9 say: a placement against the stored room, a room against every
// stored placement; a new window gets the next id.
function fakeServer(initial: RoomOut) {
  let stored = initial;
  let nextWindow = 100;
  const server = installServer({
    'PUT /api/rooms/3/placements': ({ body }) => {
      const entries = (body as { placements: PlacementIn[] }).placements;
      if (entries.some((e) => outside(e.x_m, e.y_m, stored.width_m, stored.depth_m))) {
        return { status: 422, body: { field: 'x_m', reason: 'outside_floor' } };
      }
      stored = {
        ...stored,
        plants: stored.plants.map((p) => {
          const e = entries.find((x) => x.plant_id === p.plant.plant_id);
          return e ? { ...p, x_m: e.x_m, y_m: e.y_m } : p;
        }),
      };
      return { body: stored };
    },
    'PUT /api/rooms/3': ({ body }) => {
      const room = (body as { room: { width_m: number; depth_m: number; height_m: number; name: string; windows: WindowIn[] } }).room;
      if (stored.plants.some((p) => p.x_m !== null && p.y_m !== null && outside(p.x_m, p.y_m, room.width_m, room.depth_m))) {
        return { status: 422, body: { field: 'room.width_m', reason: 'outside_floor' } };
      }
      const windows = room.windows.map((w) => windowOut({ ...w, window_id: w.window_id ?? (nextWindow += 1), obstruction: stored.windows[0]?.obstruction ?? windowOut().obstruction }));
      stored = { ...stored, name: room.name, width_m: room.width_m, depth_m: room.depth_m, height_m: room.height_m, windows, revision: stored.revision + 1 };
      return { body: stored };
    },
  });
  return { ...server, current: () => stored, setStored: (room: RoomOut) => (stored = room) };
}

describe('qa9 q37: room editor saves and rebases', () => {
  it('M083: a room widened and made shallower saves with a plant moved into the new strip', async () => {
    const base = roomOut({ width_m: 5, depth_m: 4, windows: [], plants: [plantOut(21, 'Monstera', { x_m: 1, y_m: 3.5 })] });
    const server = fakeServer(base);
    const draft: RoomDraft = draftOf(base);
    draft.width_m = 6;
    draft.depth_m = 3;
    draft.plants[0]!.x_m = 5.5;
    draft.plants[0]!.y_m = 2.5;
    const saved = await saveEdits(draft, base, () => undefined);
    expect(server.calls.map((c) => c.path)).toEqual(['/api/rooms/3', '/api/rooms/3/placements', '/api/rooms/3']);
    expect([saved.width_m, saved.depth_m]).toEqual([6, 3]);
    expect([saved.plants[0]!.x_m, saved.plants[0]!.y_m]).toEqual([5.5, 2.5]);
  });

  it('M083: a mixed resize does not send a new window twice', async () => {
    const base = roomOut({ width_m: 5, depth_m: 4, windows: [], plants: [] });
    const server = fakeServer(base);
    const draft: RoomDraft = draftOf(base);
    draft.width_m = 6;
    draft.depth_m = 3;
    draft.windows = [{ ...draftOf(roomOut()).windows[0]!, key: 'n1', window_id: null }];
    const saved = await saveEdits(draft, base, () => undefined);
    expect(saved.windows).toHaveLength(1);
    expect(server.current().windows).toHaveLength(1);
  });

  it('B056/B059: keep-mine after a lost save reply does not double the windows the server already made', () => {
    const base = roomOut({ revision: 5, windows: [], plants: [] });
    const draft = draftOf(base);
    const fresh = draftOf(roomOut({ windows: [windowOut({ window_id: 1, wall: 'A', offset_m: 0.5 }), windowOut({ window_id: 2, wall: 'A', offset_m: 2 })] }));
    draft.windows = fresh.windows.map((w, i) => ({ ...w, key: `n${i}`, window_id: null }));
    const server = roomOut({
      revision: 6,
      windows: [windowOut({ window_id: 10, wall: 'A', offset_m: 0.5 }), windowOut({ window_id: 11, wall: 'A', offset_m: 2 })],
      plants: [],
    });
    const kept = rebase(draft, server, base);
    expect(kept.windows.map((w) => [w.window_id, w.offset_m])).toEqual([[10, 0.5], [11, 2]]);
  });

  it('B059: keep-mine still keeps a window another writer added next to the member\'s new one', () => {
    const base = roomOut({ revision: 5, windows: [], plants: [] });
    const draft = draftOf(base);
    draft.windows = [{ ...draftOf(roomOut()).windows[0]!, key: 'n1', window_id: null, wall: 'A', offset_m: 0.5 }];
    const server = roomOut({ revision: 6, windows: [windowOut({ window_id: 30, wall: 'C', offset_m: 1 })], plants: [] });
    expect(rebase(draft, server, base).windows.map((w) => w.window_id)).toEqual([null, 30]);
  });

  it('B059: keep-mine does not send back a plant position the member never moved', () => {
    const base = roomOut({ revision: 5, plants: [plantOut(21, 'Monstera', { x_m: 1, y_m: 1 })] });
    const draft = { ...draftOf(base), name: 'Lounge' };
    const other = roomOut({ revision: 6, plants: [plantOut(21, 'Monstera', { x_m: 2.5, y_m: 1.5 })] });
    const kept = rebase(draft, other, base);
    expect([kept.plants[0]!.x_m, kept.plants[0]!.y_m]).toEqual([2.5, 1.5]);
    expect(placementsChanged(kept, other)).toEqual([]);
  });

  it('B059: keep-mine keeps a plant the member did move', () => {
    const base = roomOut({ revision: 5, plants: [plantOut(21, 'Monstera', { x_m: 1, y_m: 1 })] });
    const draft = draftOf(base);
    draft.plants[0]!.x_m = 3;
    const other = roomOut({ revision: 6, plants: [plantOut(21, 'Monstera', { x_m: 2.5, y_m: 1.5 })] });
    expect(rebase(draft, other, base).plants[0]!.x_m).toBe(3);
  });

  it('B059: a room-only save from a stale editor writes no placement for a plant another member moved', async () => {
    const base = roomOut({ revision: 5, windows: [], plants: [plantOut(7, 'Fern', { x_m: 1, y_m: 1 })] });
    const server = fakeServer(base);
    server.setStored({ ...base, plants: [plantOut(7, 'Fern', { x_m: 2, y_m: 1 })] }); // B moved the fern
    const draft = { ...draftOf(base), name: 'Kitchen north' };
    const saved = await saveEdits(draft, base, () => undefined);
    expect(server.calls.map((c) => c.path)).toEqual(['/api/rooms/3']);
    expect(saved.plants[0]!.x_m).toBe(2);
  });

  it('B059: a plant the member did move is still sent after a room save', async () => {
    const base = roomOut({ revision: 5, windows: [], plants: [plantOut(7, 'Fern', { x_m: 1, y_m: 1 })] });
    const server = fakeServer(base);
    const draft = { ...draftOf(base), name: 'Kitchen north' };
    draft.plants[0]!.x_m = 3;
    const saved = await saveEdits(draft, base, () => undefined);
    expect(server.calls.map((c) => c.path)).toEqual(['/api/rooms/3', '/api/rooms/3/placements']);
    expect(saved.plants[0]!.x_m).toBe(3);
  });
});
