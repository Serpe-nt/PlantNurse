import type { JSX } from 'preact';
import { BAND_LABEL, UNAVAILABLE_TEXT, UNIT } from '../../care/labels';
import type { LightVerdictOut } from '../../care/types';
import { num } from '../../charts/scale';
import { Link } from '../../shell/router';

export const SIX_MONTHS_NOTE =
  'Low light is judged on the mean of the six brightest months, so winter alone never makes a plant "too dark".';

/** The verdict in words, with the numbers behind it. Estimates are marked where they apply. */
export function LightSection({ light, plantId }: { light: LightVerdictOut; plantId: number }): JSX.Element {
  return (
    <section class="card" aria-label="Light">
      {light.state === 'species_unknown' && <p>Species unknown: the light cannot be judged against what the plant needs.</p>}
      {light.state === 'not_available' && <p>{UNAVAILABLE_TEXT[light.reason ?? ''] ?? 'The light is not available.'}</p>}
      {light.state === 'ready' && light.band && (
        <>
          <p class="verdict">
            Light: <strong>{BAND_LABEL[light.band]}</strong>
            {light.scorch && <span class="tag tag-must">Scorch risk</span>}
          </p>
          {light.basis_dli !== null && (
            <p>
              Growing-season light {num(light.basis_dli)} {UNIT}
              {light.thresholds && (
                <>
                  . Survival minimum {num(light.thresholds.survival)}, good-growth minimum {num(light.thresholds.good_growth)} {UNIT}
                </>
              )}
              .
            </p>
          )}
          <p class="hint">{SIX_MONTHS_NOTE}</p>
          {light.thresholds_are_estimate && (
            <p>
              <span class="tag tag-estimate">Estimate</span> The thresholds come from a species profile nobody has reviewed.
            </p>
          )}
        </>
      )}
      {light.height_is_estimate && (
        <p>
          <span class="tag tag-estimate">Estimate</span> The plant height was not entered, so the light is worked out for an assumed height.
        </p>
      )}
      <Link href={`/plants/${plantId}/light`} class="link-row">
        Light through the year ›
      </Link>
    </section>
  );
}
