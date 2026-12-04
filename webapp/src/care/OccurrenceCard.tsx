import type { JSX } from 'preact';
import { formatDay } from '../shell/format';
import { Link } from '../shell/router';
import type { CareActions } from './actions';
import { KIND_LABEL } from './labels';
import type { OccurrenceItem, ResponseOption } from './types';

const HINT_TEXT = { send_in_chat: 'Send it in the chat.', answer_in_chat: 'Answer it in the chat.' } as const;

function claimText(item: OccurrenceItem): string | null {
  if (!item.claim || item.claim.state === 'released') return null;
  const name = item.claim.claimant.display_name;
  return item.claim.state === 'active' ? `${name} is on it` : `${name} claimed this, not confirmed`;
}

const isWatering = (item: OccurrenceItem): boolean => item.kind === 'water' || item.kind === 'refill';

/** One task with exactly the responses the server offers for its kind; nothing here decides what is allowed. */
export function OccurrenceCard({ item, actions, showPlant = true }: { item: OccurrenceItem; actions: CareActions; showPlant?: boolean }): JSX.Element {
  const claim = claimText(item);
  const primary = (o: ResponseOption): boolean => o.response === 'watered' || o.response === 'done' || o.response === 'nothing_found';
  const when = item.overdue ? 'Overdue' : item.must_do ? 'Must be done today' : `Due ${formatDay(item.due_on)}`;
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
        {[item.room_name, item.state === 'snoozed' ? 'Snoozed' : null, `window ${formatDay(item.earliest_on)} to ${formatDay(item.latest_on)}`]
          .filter(Boolean)
          .join(' · ')}
      </p>
      {claim && <p class="occ-claim">{claim}</p>}
      {item.hint && <p>{HINT_TEXT[item.hint]}</p>}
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
            {isWatering(item) && item.kind === 'refill' ? "I'll refill this" : "I'll water this"}
          </button>
        )}
        {item.can_release_claim && (
          <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.release(item)}>
            Not me after all
          </button>
        )}
        {item.snooze_to && (
          <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.snooze(item)}>
            Snooze to {formatDay(item.snooze_to)}
          </button>
        )}
      </div>
    </section>
  );
}
