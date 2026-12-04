import type { JSX } from 'preact';
import { AdviceView } from './AdviceView';
import type { CareActions } from './actions';
import { useNow } from './hooks';
import { formatWhen } from './time';
import type { RecordRef } from './types';

export function canUndo(record: RecordRef | null, now: number): record is RecordRef {
  return record !== null && record.undo_until !== null && Date.parse(record.undo_until) > now;
}

/** The result of the last write: what was recorded and Undo; or who got there first; or what changed. */
export function CareNotice({ actions, timeZone }: { actions: CareActions; timeZone?: string | undefined }): JSX.Element | null {
  const now = useNow();
  const { notice, error, busy } = actions;
  if (!notice && !error) return null;
  return (
    <div class="notice" role="status" aria-live="polite">
      {error && (
        <p class="notice-error" role="alert">
          {error}
        </p>
      )}
      {notice?.kind === 'done' && (
        <>
          <p>{notice.text}</p>
          {notice.hint && <p>{notice.hint}</p>}
          <div class="notice-buttons">
            {canUndo(notice.record, now) && (
              <button type="button" class="button secondary" disabled={busy} onClick={() => void actions.undo(notice.record as RecordRef)}>
                Undo
              </button>
            )}
            <button type="button" class="button secondary" onClick={actions.dismiss}>
              OK
            </button>
          </div>
        </>
      )}
      {notice?.kind === 'resolved' && (
        <>
          <p>
            {notice.out.resolved_by?.display_name ?? 'The system'} already did this
            {notice.out.resolved_at ? ` at ${formatWhen(notice.out.resolved_at, timeZone)}` : ''}. Nothing was recorded.
          </p>
          <div class="notice-buttons">
            {notice.out.can_water_too && (
              <button type="button" class="button" disabled={busy} onClick={() => void actions.waterToo()}>
                I watered it too
              </button>
            )}
            <button type="button" class="button secondary" onClick={actions.dismiss}>
              OK
            </button>
          </div>
        </>
      )}
      {notice?.kind === 'changed' && (
        <>
          <p class="notice-title">The advice changed since you opened this screen. Nothing was recorded.</p>
          {notice.out.advice && <AdviceView advice={notice.out.advice.advice} extraEvidence={notice.out.evidence} />}
          <div class="notice-buttons">
            {notice.out.can_override && (
              <button type="button" class="button" disabled={busy} onClick={() => void actions.override()}>
                I already watered it
              </button>
            )}
            <button type="button" class="button secondary" onClick={actions.dismiss}>
              OK
            </button>
          </div>
        </>
      )}
    </div>
  );
}
