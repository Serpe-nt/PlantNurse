import type { JSX } from 'preact';
import type { Evidence } from './types';

/** Facts and estimates told apart in words, never by colour: the engine's own summaries, each tagged. */
export function EvidenceList({ facts, estimates }: { facts: Evidence[]; estimates: Evidence[] }): JSX.Element | null {
  if (facts.length === 0 && estimates.length === 0) return null;
  return (
    <ul class="evidence">
      {facts.map((e, i) => (
        <li key={'f' + i}>
          <span class="tag tag-fact">Fact</span> {e.summary}
        </li>
      ))}
      {estimates.map((e, i) => (
        <li key={'e' + i}>
          <span class="tag tag-estimate">Estimate</span> {e.summary}
        </li>
      ))}
    </ul>
  );
}
