import type { ComponentChildren, JSX } from 'preact';
import { ApiError, describeError } from '../api/client';
import { t } from '../i18n';

export function Loading({ label }: { label?: string }): JSX.Element {
  return (
    <div class="state" role="status" aria-live="polite">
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
        <button type="button" class="button" onClick={onRetry}>
          {t('ui.tryAgain')}
        </button>
      )}
    </div>
  );
}
