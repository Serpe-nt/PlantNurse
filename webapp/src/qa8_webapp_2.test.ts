import { afterEach, describe, expect, it } from 'vitest';
import { draftOf, freeOffset, newWindow, rebase, saveBody, type WindowDraft } from './editor/model';
import { roomOut, windowOut } from './editor/testing';
import { setLanguage, t, tn } from './i18n';
import { formatDay, formatInstantDay } from './shell/format';
import { rounded } from './charts/scale';
import { words } from './care/labels';

afterEach(() => setLanguage('en'));

describe('qa8 webapp batch 2', () => {
  it('keep my edits on top keeps a window another writer added, and honours my own delete', () => {
    const base = roomOut({ revision: 2, windows: [windowOut({ window_id: 1 }), windowOut({ window_id: 2, offset_m: 0 })] });
    const draft = { ...draftOf(base), name: 'Lounge' };
    draft.windows = draft.windows.filter((w) => w.window_id !== 2); // I deleted window 2
    const server = roomOut({ revision: 3, windows: [...base.windows, windowOut({ window_id: 9, offset_m: 3 })] });
    const ids = saveBody(rebase(draft, server, base), server.revision).room.windows.map((w) => w.window_id);
    expect(ids).toEqual([1, 9]);
  });

  it('finds a gap between off-grid neighbours', () => {
    const room = { width_m: 2.04, depth_m: 3, height_m: 2.5, rotation_deg: 0 };
    const existing = { ...newWindow(room, [], 'A')!, offset_m: 0.21, width_m: 0.8 } as WindowDraft;
    expect(freeOffset(room, [existing], 'A', 1)).toBe(1.01);
    expect(newWindow(room, [existing], 'A')).not.toBeNull();
  });

  it('says plants, not facts, for the missing-facts note', () => {
    expect(tn('home.missingFacts', 1)).toBe('1 plant has facts still to add.');
    expect(tn('home.missingFacts', 2)).toBe('2 plants have facts still to add.');
  });

  it('says "1 hour a day" for a one-hour month', () => {
    expect(tn('sun.directText', rounded(1.04), { n: '1' })).toBe('Direct sun: 1 hour a day.');
    expect(tn('sun.directText', rounded(2), { n: '2' })).toBe('Direct sun: 2 hours a day.');
  });

  it('formats English dates as en-GB, with no commas, on both day formats', () => {
    expect(formatDay('2026-12-02')).toBe('Wed 2 Dec');
    expect(formatInstantDay('2026-12-02T10:00:00Z', 'UTC')).toBe('Wed 2 Dec');
  });

  it('uses a grammatical Ukrainian label for moist_below', () => {
    setLanguage('uk');
    expect(words('level', 'moist_below')).toBe('волога глибше');
    expect(t('level.moist_below')).not.toContain('нижче');
  });
});
