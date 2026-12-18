import type { JSX } from 'preact';
import { BAND_LABEL, UNAVAILABLE_TEXT, unitDli } from '../../care/labels';
import type { LightVerdictOut } from '../../care/types';
import { num, numUnder } from '../../charts/scale';
import { t } from '../../i18n';
import { Link } from '../../shell/router';

/** The verdict in words, with the numbers behind it. Estimates are marked where they apply. */
export function LightSection({ light, plantId }: { light: LightVerdictOut; plantId: number }): JSX.Element {
  return (
    <section class="card" aria-label={t('plant.light')}>
      {light.state === 'species_unknown' && <p>{t('light.speciesUnknown')}</p>}
      {light.state === 'not_available' && <p>{UNAVAILABLE_TEXT[light.reason ?? ''] ?? t('light.na')}</p>}
      {light.state === 'ready' && light.band && (
        <>
          <p class="verdict">
            {t('light.label')}<strong>{BAND_LABEL[light.band]}</strong>
            {light.scorch && <span class="tag tag-must">{t('plant.scorch')}</span>}
          </p>
          {light.basis_dli !== null && (
            <p>
              {light.thresholds
                ? t('light.seasonThresholds', {
                    n: numUnder(light.basis_dli, [light.thresholds.survival, light.thresholds.good_growth]),
                    unit: unitDli(),
                    survival: num(light.thresholds.survival),
                    good: num(light.thresholds.good_growth),
                  })
                : t('light.season', { n: num(light.basis_dli), unit: unitDli() })}
            </p>
          )}
          <p class="hint">{t('light.sixMonths')}</p>
          {light.thresholds_are_estimate && (
            <p>
              <span class="tag tag-estimate">{t('ui.estimate')}</span> {t('light.thresholdsUnreviewed')}
            </p>
          )}
        </>
      )}
      {light.height_is_estimate && (
        <p>
          <span class="tag tag-estimate">{t('ui.estimate')}</span> {t('light.heightEstimate')}
        </p>
      )}
      <Link href={`/plants/${plantId}/light`} class="link-row">
        {t('light.throughYearLink')}
      </Link>
    </section>
  );
}
