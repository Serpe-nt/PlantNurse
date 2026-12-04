import { useCallback, useEffect, useState } from 'preact/hooks';
import { ApiError } from '../../api';
import { getHeatmap } from '../../care/endpoints';
import type { HeatmapOut, UnavailableReason } from '../../care/types';

/** While the light map is prepared: ask again after 2 s, then 5 s, then every 15 s, for 5 minutes at most. */
export const POLL_DELAYS_MS: readonly number[] = [2_000, 5_000];
export const POLL_EVERY_MS = 15_000;
export const GIVE_UP_AFTER_MS = 5 * 60_000;

/** The wait before attempt number `attempt` (0 is the first re-ask); null once the five minutes are up. */
export function pollDelay(attempt: number, elapsedMs: number): number | null {
  if (elapsedMs >= GIVE_UP_AFTER_MS) return null;
  return POLL_DELAYS_MS[attempt] ?? POLL_EVERY_MS;
}

export type HeatmapState =
  | { kind: 'loading' }
  | { kind: 'preparing' }
  | { kind: 'timeout' }
  | { kind: 'ready'; data: HeatmapOut }
  | { kind: 'unavailable'; reason: UnavailableReason | null }
  | { kind: 'error'; error: unknown };

/** Reads the cached light map; while it is being prepared (or a newer one is) asks again on the schedule above. */
export function useHeatmap(roomId: number, plantId: number | null): { state: HeatmapState; retry: () => void } {
  const [state, setState] = useState<HeatmapState>({ kind: 'loading' });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    // Keep the map on screen while another plant's suitability loads.
    setState((s) => (s.kind === 'ready' ? s : { kind: 'loading' }));
    const ask = (attempt: number): void => {
      // `keep`: a map is on screen (a newer one is coming); at the limit just stop asking, never replace it.
      const again = (keep = false): void => {
        const delay = pollDelay(attempt, Date.now() - started);
        if (delay === null) {
          if (!keep) setState({ kind: 'timeout' });
        } else timer = setTimeout(() => ask(attempt + 1), delay);
      };
      getHeatmap(roomId, plantId).then(
        (answer) => {
          if (!live) return;
          if (answer.state === 'ready') {
            setState({ kind: 'ready', data: answer });
            if (answer.stale) again(true);
          } else if (answer.state === 'preparing') {
            setState({ kind: 'preparing' });
            again();
          } else setState({ kind: 'unavailable', reason: answer.reason });
        },
        (error: unknown) => live && setState({ kind: 'error', error }),
      );
    };
    ask(0);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [roomId, plantId, tick]);
  const retry = useCallback(() => setTick((n) => n + 1), []);
  return { state, retry };
}

export const isOutdoorRefusal = (error: unknown): boolean => error instanceof ApiError && error.kind === 'validation';
