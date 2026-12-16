import type { JSX } from 'preact';
import { t } from '../i18n';
import { formatDay } from '../shell/format';
import { Link } from '../shell/router';
import type { CareActions } from './actions';
import { KIND_LABEL } from './labels';
import type { OccurrenceItem, ResponseOption } from './types';

const HINT_KEY = { send_in_chat: 'care.hintSend', answer_in_chat: 'care.hintAnswer' } as const;

function claimText(item: OccurrenceItem): string | null {
  if (!item.claim || item.claim.state === 'released') return null;
  const name = item.claim.claimant.display_name;
  return t(item.claim.state === 'active' ? 'care.claimActive' : 'care.claimPending', { name });
}

/** One task with exactly the responses the server offers for its kind; nothing here decides what is allowed. */
export function OccurrenceCard({ item, actions, showPlant = true }: { item: OccurrenceItem; actions: CareActions; showPlant?: boolean }): JSX.Element {
  const claim = claimText(item);
  const primary = (o: ResponseOption): boolean => o.response === 'watered' || o.response === 'done' || o.response === 'nothing_found';
  const when = item.overdue ? t('care.overdue') : item.must_do ? t('care.mustToday') : t('care.due', { day: formatDay(item.due_on) });
  return (
    <section class="card occ" aria-label={`${KIND_LABEL[item.kind]} ${item.plant.nickname}`}>
      <div class="occ-head">
        <span class="occ-title">
          {KIND_LABEL[item.kind]}
          {showPlant && (
            <>
              {' · '}
              <Link href={`/plants/${item.plant.plant_id}`}>{item.plant.nickname}</Link>
            </>
          )}
        </span>
        <span class={'tag' + (item.must_do ? ' tag-must' : '')}>{when}</span>
      </div>
      <p class="hint">
        {[item.room_name, item.state === 'snoozed' ? t('care.snoozed') : null, t('care.window', { from: formatDay(item.earliest_on), to: formatDay(item.latest_on) })]
          .filter(Boolean)
          .join(' · ')}
      </p>
      {claim && <p class="occ-claim">{claim}</p>}
      {item.hint && <p>{t(HINT_KEY[item.hint])}</p>}
      <div class="occ-buttons">
        {item.responses.map((option) => (
          <button
            key={[option.response, option.level, option.observation].join(':')}
            type="button"
            class={primary(option) ? 'button' : 'button secondary'}
            disabled={actions.busy}
            onClick={() => void actions.complete(item, option)}
          >
            {option.label}
          </button>
        ))}
        {item.can_claim && (
          <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.claim(item)}>
            {t(item.kind === 'refill' ? 'care.claimRefill' : 'care.claimWater')}
          </button>
        )}
        {item.can_release_claim && (
          <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.release(item)}>
            {t('care.release')}
          </button>
        )}
        {item.snooze_to && (
          <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.snooze(item)}>
            {t('care.snoozeTo', { day: formatDay(item.snooze_to) })}
          </button>
        )}
      </div>
    </section>
  );
}
