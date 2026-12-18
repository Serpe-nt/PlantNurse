import type { JSX } from 'preact';
import { t } from '../i18n';
import { AdviceView } from './AdviceView';
import type { CareActions } from './actions';
import { useNow } from './hooks';
import { formatWhen } from './time';
import type { RecordRef } from './types';

export function canUndo(record: RecordRef | null, now: number): record is RecordRef {
  return record !== null && record.undo_until !== null && Date.parse(record.undo_until) > now;
}

const resolver = (out: { resolved_by: { display_name: string } | null }): string => out.resolved_by?.display_name ?? t('care.theSystem');

/** The result of the last write: what was recorded and Undo; or who got there first; or what changed. */
export function CareNotice({ actions, timeZone }: { actions: CareActions; timeZone?: string | undefined }): JSX.Element {
  const now = useNow();
  const { notice, error, busy } = actions;
  // The live region stays mounted while empty, so a later confirmation is an update screen readers announce.
  if (!notice && !error) return <div class="notice-live" role="status" aria-live="polite" />;
  return (
    <div class="notice-live" role="status" aria-live="polite">
      <div class="notice">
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
                  {t('ui.undo')}
                </button>
              )}
              <button type="button" class="button secondary" onClick={actions.dismiss}>
                {t('ui.ok')}
              </button>
            </div>
          </>
        )}
        {notice?.kind === 'resolved' && (
          <>
            <p>
              {notice.out.resolved_at
                ? t('care.resolvedAt', { name: resolver(notice.out), time: formatWhen(notice.out.resolved_at, timeZone) })
                : t('care.resolved', { name: resolver(notice.out) })}
            </p>
            <div class="notice-buttons">
              {notice.out.can_water_too && (
                <button type="button" class="button" disabled={busy} onClick={() => void actions.waterToo()}>
                  {t('care.wateredToo')}
                </button>
              )}
              <button type="button" class="button secondary" onClick={actions.dismiss}>
                {t('ui.ok')}
              </button>
            </div>
          </>
        )}
        {notice?.kind === 'changed' && (
          <>
            <p class="notice-title">{t('care.changed')}</p>
            {notice.out.advice && <AdviceView advice={notice.out.advice.advice} extraEvidence={notice.out.evidence} refill={notice.item.kind === 'refill' || notice.item.kind === 'reservoir_check'} />}
            <div class="notice-buttons">
              {notice.out.can_override && (
                <button type="button" class="button" disabled={busy} onClick={() => void actions.override()}>
                  {t('care.alreadyWatered')}
                </button>
              )}
              <button type="button" class="button secondary" onClick={actions.dismiss}>
                {t('ui.ok')}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
