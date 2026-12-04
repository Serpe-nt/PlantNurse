import type { JSX } from 'preact';
import { formatDay } from '../shell/format';
import { EvidenceList } from './EvidenceList';
import { ADVICE_ACTION, ESTIMATE_FLAG_TEXT, FEED_TEXT } from './labels';
import type { GuardedAdvice } from './types';

/** What may be advised now, with its evidence. The date is an estimate: the engine says so, we say so. */
export function AdviceView({ advice, extraEvidence = [] }: { advice: GuardedAdvice; extraEvidence?: GuardedAdvice['evidence'] }): JSX.Element {
  // The advice-changed evidence repeats the advice's own facts as separate objects: one line per record (or wording).
  const seen = new Set<string>();
  const facts = [...advice.evidence, ...extraEvidence.filter((e) => !e.is_estimate)].filter((e) => {
    const keys = [e.record_ref, e.summary].filter((k): k is string => k !== null);
    if (keys.some((k) => seen.has(k))) return false;
    keys.forEach((k) => seen.add(k));
    return true;
  });
  return (
    <div class="advice">
      <p class="advice-action">{ADVICE_ACTION[advice.action]}</p>
      {advice.next_on && (
        <p>
          Expected next: {formatDay(advice.next_on)} <span class="tag tag-estimate">Estimate</span>
        </p>
      )}
      {advice.amount_range_ml ? (
        <p>
          About {advice.amount_range_ml[0]}–{advice.amount_range_ml[1]} ml <span class="tag tag-estimate">Estimate</span>
        </p>
      ) : advice.amount_ml ? (
        <p>
          About {advice.amount_ml} ml <span class="tag tag-estimate">Estimate</span>
        </p>
      ) : null}
      {advice.technique && <p>{advice.technique}</p>}
      <p>{FEED_TEXT[advice.feed]}.</p>
      {advice.holds.map((h) => (
        <p key={h.kind} class="advice-hold">
          Hold on {h.kind === 'water' ? 'watering' : 'feeding'}: {h.reason}
        </p>
      ))}
      {advice.alerts.map((a) => (
        <p key={a.summary} class="advice-hold">
          {a.summary}
        </p>
      ))}
      <EvidenceList facts={facts} estimates={advice.estimates} />
      {advice.estimate_flags.length > 0 && (
        <p class="hint">
          Estimate because{' '}
          {advice.estimate_flags.map((f) => ESTIMATE_FLAG_TEXT[f] ?? f.replace(/_/g, ' ')).join('; ')}.
        </p>
      )}
    </div>
  );
}
