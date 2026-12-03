// Undo for the editing session: a stack of earlier states.
export interface History<T> {
  present: T;
  past: T[];
  tag: string | null; // the kind of the last change, so a run of keystrokes in one field is one step
}

const LIMIT = 100;

export const start = <T>(present: T): History<T> => ({ present, past: [], tag: null });

/** Make a change. Consecutive changes with the same tag replace each other instead of stacking. */
export function commit<T>(history: History<T>, next: T, tag: string | null = null): History<T> {
  if (tag !== null && tag === history.tag) return { ...history, present: next };
  return { present: next, past: [...history.past, history.present].slice(-LIMIT), tag };
}

/** The same present with no earlier steps: after a save. */
export const reset = <T>(present: T): History<T> => start(present);

export function undo<T>(history: History<T>): History<T> {
  const previous = history.past[history.past.length - 1];
  if (previous === undefined) return history;
  return { present: previous, past: history.past.slice(0, -1), tag: null };
}

export const canUndo = (history: History<unknown>): boolean => history.past.length > 0;
