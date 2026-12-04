import { describe, expect, it } from 'vitest';
import type { TimelineOut } from '../../care/types';
import { statusSegments, togglePick } from './ribbon';

const change = (at: string, to: 'healthy' | 'stressed' | 'critical', from: 'healthy' | 'stressed' | 'critical' | null = null) =>
  ({ type: 'status' as const, happened_at: at, old_status: from, new_status: to, source: 'admin', reason: null, member: null });

describe('the status ribbon', () => {
  it('runs each status from its change to the next one, the last to now', () => {
    const items: TimelineOut['items'] = [change('2026-11-11T00:00:00Z', 'healthy', 'stressed'), change('2026-11-01T00:00:00Z', 'stressed', 'healthy')];
    const segments = statusSegments(items, Date.parse('2026-11-21T00:00:00Z'));
    expect(segments.map((s) => [s.status, s.days])).toEqual([['stressed', 10], ['healthy', 10]]);
    expect(segments[0]?.until).toBe('2026-11-11T00:00:00Z');
    expect(segments[1]?.until).toBeNull();
  });
  it('is empty without a recorded change', () => {
    expect(statusSegments([], 0)).toEqual([]);
  });
});

describe('picking two photos to compare', () => {
  it('selects, unselects, and replaces the first pick with a third', () => {
    expect(togglePick([], 1)).toEqual([1]);
    expect(togglePick([1], 2)).toEqual([1, 2]);
    expect(togglePick([1, 2], 1)).toEqual([2]);
    expect(togglePick([1, 2], 3)).toEqual([2, 3]);
  });
});
