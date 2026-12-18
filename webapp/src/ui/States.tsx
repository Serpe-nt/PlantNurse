import type { ComponentChildren, JSX } from 'preact';
import { useEffect, useRef } from 'preact/hooks';
import { ApiError, describeError } from '../api/client';
import { t } from '../i18n';

/** When "Try again" was last pressed: the Loading that replaces the error then takes the focus it lost. */
let retriedAt = Number.NEGATIVE_INFINITY;
const RETRY_FOCUS_WINDOW_MS = 1000;

export function Loading({ label }: { label?: string }): JSX.Element {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (Date.now() - retriedAt < RETRY_FOCUS_WINDOW_MS) {
      retriedAt = Number.NEGATIVE_INFINITY;
      ref.current?.focus({ preventScroll: true });
    }
  }, []);
  return (
    <div class="state" role="status" aria-live="polite" tabIndex={-1} ref={ref}>
      <span class="spinner" aria-hidden="true" />
      <p class="state-hint">{label ?? t('ui.loading')}…</p>
    </div>
  );
}

interface EmptyProps {
  title: string;
  hint?: string;
  children?: ComponentChildren;
}

export function EmptyState({ title, hint, children }: EmptyProps): JSX.Element {
  return (
    <div class="state">
      <p class="state-title">{title}</p>
      {hint && <p class="state-hint">{hint}</p>}
      {children}
    </div>
  );
}

interface ErrorProps {
  error: unknown;
  onRetry?: () => void;
}

export function ErrorState({ error, onRetry }: ErrorProps): JSX.Element {
  // After a 401 or 403 retrying cannot help: the message says what to do.
  const final = error instanceof ApiError && (error.kind === 'session_expired' || error.kind === 'not_a_member');
  return (
    <div class="state" role="alert">
      <p class="state-title">{describeError(error)}</p>
      {onRetry && !final && (
        <button
          type="button"
          class="button"
          onClick={() => {
            retriedAt = Date.now();
            onRetry();
          }}
        >
          {t('ui.tryAgain')}
        </button>
      )}
    </div>
  );
}
