import type { PlantStatus, TimelineOut, TimelineStatus } from '../../care/types';

export interface Segment {
  status: PlantStatus;
  from: string;
  /** The next change, or null for the current status. */
  until: string | null;
  days: number;
}

const DAY_MS = 86_400_000;

/** The status periods the history shows: from each recorded change to the next one (or to `now`). */
export function statusSegments(items: TimelineOut['items'], now: number): Segment[] {
  const changes = items.filter((i): i is TimelineStatus => i.type === 'status').sort((a, b) => Date.parse(a.happened_at) - Date.parse(b.happened_at));
  return changes.map((change, i) => {
    const until = changes[i + 1]?.happened_at ?? null;
    const end = until ? Date.parse(until) : now;
    return { status: change.new_status, from: change.happened_at, until, days: Math.max(0, (end - Date.parse(change.happened_at)) / DAY_MS) };
  });
}

/** Tap a photo: select it, or unselect it; a third replaces the one picked first. Returns at most two IDs. */
export function togglePick(picked: readonly number[], id: number): number[] {
  if (picked.includes(id)) return picked.filter((p) => p !== id);
  return [...picked, id].slice(-2);
}
