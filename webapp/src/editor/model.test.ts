import { describe, expect, it } from 'vitest';
import { draftOf, freeOffset, geometryChanged, isDirty, newWindow, placementsChanged, placementsFirst, rebase, saveBody } from './model';
import { plantOut, roomOut, windowOut } from './testing';

describe('the editor model', () => {
  it('saves exactly what it loaded, so an untouched room is not dirty', () => {
    const room = roomOut();
    expect(isDirty(draftOf(room), room)).toBe(false);
    expect(saveBody(draftOf(room), 2).room.windows[0]).toMatchObject({ window_id: 11, obstruction: { preset: 'open_sky' }, overhang_depth_m: null });
  });

  it('sends a preset as the preset and a custom horizon as its elevations', () => {
    const custom = windowOut({ obstruction: { elevations: Array.from({ length: 24 }, () => 20), preset: null } });
    const body = saveBody(draftOf(roomOut({ windows: [custom] })), 2);
    expect(body.room.windows[0]?.obstruction).toEqual({ elevations: Array.from({ length: 24 }, () => 20) });
  });

  it('rounds lengths to the millimetre', () => {
    const draft = draftOf(roomOut());
    draft.width_m = 4.0004;
    draft.windows[0] = { ...draft.windows[0]!, offset_m: 1.2346 };
    const body = saveBody(draft, 2);
    expect(body.room.width_m).toBe(4);
    expect(body.room.windows[0]?.offset_m).toBe(1.235);
    expect(geometryChanged(draft, roomOut())).toBe(true);
  });

  it('sends only the plants that moved, and a width nobody entered is not sent as a value', () => {
    const base = roomOut();
    const draft = draftOf(base);
    draft.plants[1] = { ...draft.plants[1]!, x_m: 3.5 };
    expect(placementsChanged(draft, base)).toEqual([
      { plant_id: 22, x_m: 3.5, y_m: 2, height_preset: null, canopy_height_m: null, canopy_width_m: null }, // a plain move: no height
    ]);
    draft.plants[0] = { ...draft.plants[0]!, canopy_width_m: 0.6, width_is_estimate: false, height_preset: 'exact', canopy_height_m: 0.75 };
    expect(placementsChanged(draft, base)[0]).toEqual({ plant_id: 21, x_m: 1, y_m: 1, height_preset: 'exact', canopy_height_m: 0.75, canopy_width_m: 0.6 });
  });

  describe('a default height estimate', () => {
    const estimate = { height_preset: 'table', canopy_height_m: 0.8, height_source: 'default', height_is_estimate: true } as const;
    const base = roomOut({ plants: [plantOut(21, 'Fig', { x_m: 2, y_m: 2, ...estimate })] });

    it('moves without a height, so the service keeps the estimate', () => {
      const draft = draftOf(base);
      draft.plants[0] = { ...draft.plants[0]!, x_m: 3 };
      expect(placementsChanged(draft, base)).toEqual([
        { plant_id: 21, x_m: 3, y_m: 2, height_preset: null, canopy_height_m: null, canopy_width_m: null },
      ]);
    });

    it('goes as the preset the user chose, even the one it already names', () => {
      for (const preset of ['floor', 'table'] as const) {
        const draft = draftOf(base);
        draft.plants[0] = { ...draft.plants[0]!, height_preset: preset, height_is_estimate: false };
        const [entry] = placementsChanged(draft, base);
        expect(entry).toMatchObject({ height_preset: preset, canopy_height_m: null });
      }
    });

    it('goes as the exact value the user typed', () => {
      const draft = draftOf(base);
      draft.plants[0] = { ...draft.plants[0]!, height_preset: 'exact', canopy_height_m: 1.1, height_is_estimate: false };
      expect(placementsChanged(draft, base)[0]).toMatchObject({ height_preset: 'exact', canopy_height_m: 1.1 });
    });

    it('is not sent when nothing about the plant changed', () => {
      expect(placementsChanged(draftOf(base), base)).toEqual([]);
    });
  });

  it('sends no height for a plant with a chosen preset that only moves', () => {
    const base = roomOut({ plants: [plantOut(21, 'Fig', { x_m: 2, y_m: 2, height_preset: 'table', canopy_height_m: 0.9 })] });
    const draft = draftOf(base);
    draft.plants[0] = { ...draft.plants[0]!, y_m: 3 };
    expect(placementsChanged(draft, base)[0]).toMatchObject({ height_preset: null, canopy_height_m: null });
  });

  it('sends the height when the member picked another preset or typed another value, with or without a move', () => {
    const base = roomOut({ plants: [plantOut(21, 'Fig', { x_m: 2, y_m: 2, height_preset: 'table', canopy_height_m: 0.9 })] });
    const picked = draftOf(base);
    picked.plants[0] = { ...picked.plants[0]!, height_preset: 'shelf', height_is_estimate: false };
    expect(placementsChanged(picked, base)[0]).toMatchObject({ x_m: 2, y_m: 2, height_preset: 'shelf', canopy_height_m: null });
    const typed = draftOf(base);
    typed.plants[0] = { ...typed.plants[0]!, height_preset: 'exact', canopy_height_m: 1.05, height_is_estimate: false };
    expect(placementsChanged(typed, base)[0]).toMatchObject({ height_preset: 'exact', canopy_height_m: 1.05 });
  });

  it('does not send a plant whose place on the floor is not known', () => {
    const base = roomOut({ plants: [plantOut(21, 'Ghost', { x_m: null, y_m: null })] });
    const draft = draftOf(base);
    draft.plants[0] = { ...draft.plants[0]!, height_preset: 'shelf' };
    expect(placementsChanged(draft, base)).toEqual([]);
  });

  it('puts the placements first only when the room shrinks', () => {
    const base = roomOut();
    const draft = draftOf(base);
    expect(placementsFirst(draft, base)).toBe(false);
    expect(placementsFirst({ ...draft, width_m: 4.5 }, base)).toBe(true);
    expect(placementsFirst({ ...draft, width_m: 6 }, base)).toBe(false);
  });

  it('rebases onto a newer server copy: a window the server dropped becomes new, other plants arrive', () => {
    const mine = draftOf(roomOut());
    mine.plants[0] = { ...mine.plants[0]!, x_m: 2 };
    const theirs = roomOut({ revision: 7, windows: [], plants: [plantOut(21, 'Monstera'), plantOut(23, 'Fern')] });
    const merged = rebase(mine, theirs);
    expect(merged.windows[0]?.window_id).toBeNull();
    expect(merged.plants.map((p) => [p.plant_id, p.x_m])).toEqual([[21, 2], [23, 1]]);
  });

  it('finds the first free place on a wall, or none when it is full', () => {
    const draft = draftOf(roomOut());
    const wallB = draft.windows[0]!; // 1.5 to 2.5 m on wall B, which is 4 m long
    expect(freeOffset(draft, draft.windows, 'B', 1)).toBe(0);
    expect(freeOffset(draft, [{ ...wallB, offset_m: 0 }], 'B', 1)).toBe(1);
    expect(freeOffset(draft, [{ ...wallB, offset_m: 0, width_m: 4 }], 'B', 1)).toBeNull();
    expect(newWindow(draft, draft.windows, 'A')).toMatchObject({ wall: 'A', offset_m: 0, width_m: 1, glazing: 'double', glazed_fraction: 0.75, reveal_depth_m: 0.2 });
  });
});
