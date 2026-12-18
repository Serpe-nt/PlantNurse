import type { JSX } from 'preact';
import { useState } from 'preact/hooks';
import { useResource } from '../../api';
import { getMonthlyLight } from '../../care/endpoints';
import { UNAVAILABLE_TEXT, unitDli } from '../../care/labels';
import { monthName } from '../../care/time';
import type { MonthlyLightOut } from '../../care/types';
import { Attribution } from '../../charts/Attribution';
import { levelValues, num, rounded, scaleMax, sunValues } from '../../charts/scale';
import { SunChart } from '../../charts/SunChart';
import { hasKey, t, tn, type Key } from '../../i18n';
import { Link } from '../../shell/router';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import '../../care/care.css';
import '../../charts/charts.css';

export function MonthlyView({ data }: { data: MonthlyLightOut }): JSX.Element {
  const [picked, setPicked] = useState<number | null>(null);
  const selected = picked ?? data.current_month;
  const month = data.months.find((m) => m.month === selected);
  const levelMax = scaleMax(data.months.map((m) => m.dli_level), data.thresholds ? [data.thresholds.good_growth, data.thresholds.survival] : []);
  const sunMax = scaleMax(data.months.map((m) => m.sun_hours));
  return (
    <>
      <SunChart
        title={t('sun.levelTitle')}
        unit={unitDli()}
        values={levelValues(data.months)}
        max={levelMax}
        thresholds={data.thresholds}
        currentMonth={data.current_month}
        selected={selected}
        onSelect={setPicked}
      />
      <div class="month-chips" role="group" aria-label={t('ui.month')}>
        {data.months.map((m) => (
          <button
            key={m.month}
            type="button"
            class="month-chip"
            aria-pressed={m.month === selected}
            aria-current={m.month === data.current_month ? 'date' : undefined}
            onClick={() => setPicked(m.month)}
          >
            {monthName(m.month)}
            {m.month === data.current_month && (
              <>
                <span aria-hidden="true"> •</span>
                <span class="sr-only"> {t('sun.thisMonth')}</span>
              </>
            )}
          </button>
        ))}
      </div>
      {month && (
        <section class="card" aria-live="polite">
          <p>
            <strong>{monthName(month.month, 'long')}</strong>
            {month.month === data.current_month ? <> {t('sun.thisMonth')}</> : ''}
          </p>
          <p>
            {t('sun.levelText', { n: num(month.dli_level), unit: unitDli() })}
          </p>
          <p class="hint">
            {t('sun.tiltedText', { n: num(month.dli_tilted), unit: unitDli() })}
          </p>
          <p>{tn('sun.directText', rounded(month.sun_hours), { n: num(month.sun_hours) })}</p>
        </section>
      )}
      <SunChart
        title={t('sun.sunTitle')}
        unit={t('sun.hoursPerDay')}
        values={sunValues(data.months)}
        max={sunMax}
        currentMonth={data.current_month}
        selected={selected}
        onSelect={setPicked}
      />
      <p class="hint">{t('sun.directNote')}</p>
      {data.thresholds ? (
        <p>
          {t(data.light_class ? 'sun.thresholdsFor' : 'sun.thresholdsPlain', {
            class: data.light_class ? (hasKey(`sun.class.${data.light_class}`) ? t(`sun.class.${data.light_class}` as Key) : data.light_class) : '',
            survival: num(data.thresholds.survival),
            good: num(data.thresholds.good_growth),
            unit: unitDli(),
          })}
        </p>
      ) : (
        <p>{t('sun.noThresholds')}</p>
      )}
      {data.thresholds && data.thresholds_are_estimate && (
        <p>
          <span class="tag tag-estimate">{t('ui.estimate')}</span> {t('light.thresholdsUnreviewed')}
        </p>
      )}
      {data.height_is_estimate && (
        <p>
          <span class="tag tag-estimate">{t('ui.estimate')}</span> {t('light.heightEstimate')}
        </p>
      )}
      <p class="hint">{t('light.sixMonths')}</p>
    </>
  );
}

export function SunChartScreen({ params }: { params: Record<string, string> }): JSX.Element {
  const plantId = Number(params['id']);
  const light = useResource(() => getMonthlyLight(plantId), [plantId]);
  return (
    <main>
      <h1>{t('sun.title')}</h1>
      {light.status === 'loading' && !light.data && <Loading />}
      {light.status === 'error' && <ErrorState error={light.error} onRetry={light.reload} />}
      {light.data?.state === 'not_available' && (
        <EmptyState title={t('sun.notAvailable')} hint={UNAVAILABLE_TEXT[light.data.reason ?? ''] ?? t('ui.tryLater')} />
      )}
      {light.data?.state === 'ready' && <MonthlyView data={light.data} />}
      <Attribution />
      <p>
        <Link href={`/plants/${plantId}`} class="link-row">{t('ui.backToPlant')}</Link>
      </p>
    </main>
  );
}
