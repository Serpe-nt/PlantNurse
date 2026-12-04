import type { JSX } from 'preact';
import { useState } from 'preact/hooks';
import { useResource } from '../../api';
import { getMonthlyLight } from '../../care/endpoints';
import { UNAVAILABLE_TEXT, UNIT } from '../../care/labels';
import { monthName } from '../../care/time';
import type { MonthlyLightOut } from '../../care/types';
import { Attribution } from '../../charts/Attribution';
import { levelValues, num, scaleMax, sunValues } from '../../charts/scale';
import { SunChart } from '../../charts/SunChart';
import { Link } from '../../shell/router';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import '../../care/care.css';
import '../../charts/charts.css';

const CLASS_TEXT: Record<string, string> = {
  low_light: 'low-light plant',
  medium: 'medium-light plant',
  bright_indirect: 'bright indirect light plant',
  some_direct_sun: 'some-direct-sun plant',
  full_sun: 'full-sun plant',
};

export function MonthlyView({ data }: { data: MonthlyLightOut }): JSX.Element {
  const [picked, setPicked] = useState<number | null>(null);
  const selected = picked ?? data.current_month;
  const month = data.months.find((m) => m.month === selected);
  const levelMax = scaleMax(data.months.map((m) => m.dli_level), data.thresholds ? [data.thresholds.good_growth, data.thresholds.survival] : []);
  const sunMax = scaleMax(data.months.map((m) => m.sun_hours));
  return (
    <>
      <SunChart
        title="Daily light on the level plane"
        unit={UNIT}
        values={levelValues(data.months)}
        max={levelMax}
        thresholds={data.thresholds}
        currentMonth={data.current_month}
        selected={selected}
        onSelect={setPicked}
      />
      <div class="month-chips" role="group" aria-label="Month">
        {data.months.map((m) => (
          <button key={m.month} type="button" class="month-chip" aria-pressed={m.month === selected} onClick={() => setPicked(m.month)}>
            {monthName(m.month)}
            {m.month === data.current_month ? ' •' : ''}
          </button>
        ))}
      </div>
      {month && (
        <section class="card" aria-live="polite">
          <p>
            <strong>{monthName(month.month, 'long')}</strong>
            {month.month === data.current_month ? ' (this month)' : ''}
          </p>
          <p>
            Level plane at the canopy: {num(month.dli_level)} {UNIT}. This is the value the thresholds are compared with.
          </p>
          <p class="hint">
            Tilted plane: {num(month.dli_tilted)} {UNIT} (extra information).
          </p>
          <p>Direct sun: {num(month.sun_hours)} hours a day.</p>
        </section>
      )}
      <SunChart
        title="Direct sun"
        unit="hours per day"
        values={sunValues(data.months)}
        max={sunMax}
        currentMonth={data.current_month}
        selected={selected}
        onSelect={setPicked}
      />
      <p class="hint">An hour counts as direct sun when the beam reaches the plant and the direct sunlight is at least 120 W/m².</p>
      {data.thresholds ? (
        <p>
          {data.light_class ? `Thresholds for a ${CLASS_TEXT[data.light_class] ?? data.light_class}: ` : ''}survival {num(data.thresholds.survival)},
          good growth {num(data.thresholds.good_growth)} {UNIT}.
        </p>
      ) : (
        <p>The species is unknown, so there are no thresholds to compare with.</p>
      )}
      {data.thresholds && data.thresholds_are_estimate && (
        <p>
          <span class="tag tag-estimate">Estimate</span> The thresholds come from a species profile nobody has reviewed.
        </p>
      )}
      {data.height_is_estimate && (
        <p>
          <span class="tag tag-estimate">Estimate</span> The plant height was not entered, so the light is worked out for an assumed height.
        </p>
      )}
      <p class="hint">Low light is judged on the mean of the six brightest months, so winter alone never makes a plant "too dark".</p>
    </>
  );
}

export function SunChartScreen({ params }: { params: Record<string, string> }): JSX.Element {
  const plantId = Number(params['id']);
  const light = useResource(() => getMonthlyLight(plantId), [plantId]);
  return (
    <main>
      <h1>Light through the year</h1>
      {light.status === 'loading' && !light.data && <Loading />}
      {light.status === 'error' && <ErrorState error={light.error} onRetry={light.reload} />}
      {light.data?.state === 'not_available' && (
        <EmptyState title="Light is not available" hint={UNAVAILABLE_TEXT[light.data.reason ?? ''] ?? 'Try again later.'} />
      )}
      {light.data?.state === 'ready' && <MonthlyView data={light.data} />}
      <Attribution />
      <p>
        <Link href={`/plants/${plantId}`} class="link-row">Back to the plant</Link>
      </p>
    </main>
  );
}
