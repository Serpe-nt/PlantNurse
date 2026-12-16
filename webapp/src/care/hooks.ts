import { useCallback, useEffect, useRef, useState } from 'preact/hooks';
import { ApiError, describeError } from '../api';
import { haptic } from '../shell/haptics';

/** The current time, refreshed every `everyMs`, so a "10 minutes to undo" button disappears on time. */
export function useNow(everyMs = 5_000): number {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), everyMs);
    return () => clearInterval(id);
  }, [everyMs]);
  return now;
}

/** What a refused write says to a person. Codes are the `Refused` codes of the care endpoints. */
const REFUSED: Record<string, string> = {
  undo_expired: 'Too late to undo: the ten minutes have passed.',
  not_allowed: 'This task cannot be snoozed.',
  past_limit: 'This task cannot be snoozed any further.',
  not_open_yet: 'This task is not due yet.',
  already_claimed: 'Someone else is already on it.',
  not_claimable: 'This task cannot be claimed.',
  not_an_alert: 'This is not an alert.',
  cancelled: 'This alert was cancelled.',
  no_claim: 'Nobody holds this task any more.',
  unchanged: 'Nothing changed.',
  one_level_at_a_time: 'Change it one level at a time.',
  system_cannot_improve: 'Only a person can mark this as better.',
  not_pending: 'This was already dealt with.',
};

export function careError(error: unknown): string {
  if (error instanceof ApiError && error.kind === 'refused') return REFUSED[error.message] ?? describeError(error);
  return describeError(error);
}

/** One write at a time per screen: `run` is ignored while another is in flight. Errors become text. */
export function useAction(): {
  busy: boolean;
  error: string | null;
  run: <T>(task: () => Promise<T>) => Promise<T | undefined>;
  clearError: () => void;
} {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const flying = useRef(false);
  const run = useCallback(async <T,>(task: () => Promise<T>): Promise<T | undefined> => {
    if (flying.current) return undefined;
    flying.current = true;
    setBusy(true);
    setError(null);
    try {
      return await task();
    } catch (failure) {
      haptic.error();
      setError(careError(failure));
      return undefined;
    } finally {
      flying.current = false;
      setBusy(false);
    }
  }, []);
  return { busy, error, run, clearError: useCallback(() => setError(null), []) };
}
