import type { JSX } from 'preact';
import { t } from '../i18n';
import type { CareActions } from './actions';
import { CARE_LABEL } from './labels';
import type { CareKind, CheckWording } from './types';

/** Care logged without a task (web-api.md 11.3), and the reading wording for this plant's medium and class. */
export function QuickCare({ plantId, kinds, check, actions }: { plantId: number; kinds: CareKind[]; check: CheckWording | null; actions: CareActions }): JSX.Element {
  return (
    <div class="quick">
      <div class="occ-buttons">
        {kinds.map((kind) => (
          <button key={kind} type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.care(plantId, kind)}>
            {CARE_LABEL[kind] ?? kind}
          </button>
        ))}
        <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.growth(plantId)}>
          {t('care.newGrowth')}
        </button>
      </div>
      {check ? (
        <>
          <p class="quick-question">{check.question}</p>
          <p class="hint">{check.method_hint}</p>
          {check.note && <p class="hint">{check.note}</p>}
          <div class="occ-buttons">
            {check.answers.map((answer) => (
              <button
                key={answer.level}
                type="button"
                class="button secondary"
                disabled={actions.busy}
                onClick={() =>
                  void actions.reading(plantId, {
                    response: 'reading', label: answer.label, check_kind: check.check_kind, level: answer.level, observation: null,
                  })
                }
              >
                {answer.label}
              </button>
            ))}
          </div>
        </>
      ) : (
        <p class="hint">{t('care.noReading')}</p>
      )}
    </div>
  );
}
