import type { JSX } from 'preact';
import { getMe, useImage, useResource } from '../../api';
import { useCareActions, type CareActions } from '../../care/actions';
import { AdviceView } from '../../care/AdviceView';
import { AlertCard } from '../../care/AlertCard';
import { canUndo, CareNotice } from '../../care/CareNotice';
import { getPlantDetail } from '../../care/endpoints';
import { useNow } from '../../care/hooks';
import { BAND_LABEL, CARE_PAST, meaningText, STATUS_LABEL, unitDli, words } from '../../care/labels';
import { OccurrenceCard } from '../../care/OccurrenceCard';
import { QuickCare } from '../../care/QuickCare';
import { formatWhen } from '../../care/time';
import type { CareEntryOut, PlantDetailOut, ReadingOut, RecordRef } from '../../care/types';
import { num } from '../../charts/scale';
import { fmtNum, labelledEstimate, t } from '../../i18n';
import { formatDay, formatInstantDay } from '../../shell/format';
import { Link } from '../../shell/router';
import { ErrorState, Loading } from '../../ui/States';
import { LightSection } from './LightSection';
import '../../care/care.css';
import './plant.css';

function Photo({ id, name }: { id: number | null; name: string }): JSX.Element | null {
  const image = useImage(id, 'thumbnail');
  if (id === null) return null;
  return image.url ? <img class="plant-photo" src={image.url} alt={t('plant.latestPhoto', { name })} /> : <div class="plant-photo plant-photo-empty">{t(image.failed ? 'plant.photoUnavailable' : 'care.loadingPhoto')}</div>;
}

// Sizes as typed: at most 2 decimals, no trailing zeros (14.25 stays 14.25).
const size = (value: number): string => fmtNum(Number(value.toFixed(2)));

// "18 × 16 cm" when both are known, "18 cm wide" or "16 cm deep" for one alone.
function potSize(f: PlantDetailOut['facts']): string | null {
  const w = f.pot_diameter_cm;
  const h = f.pot_height_cm;
  if (w && h) return t('plant.cm.both', { w: size(w), h: size(h) });
  if (w) return t('plant.cm.wide', { n: size(w) });
  return h ? t('plant.cm.deep', { n: size(h) }) : null;
}

function Facts({ data, timeZone }: { data: PlantDetailOut; timeZone: string | undefined }): JSX.Element {
  const f = data.facts;
  const p = data.placement;
  const species = f.species_name
    ? f.species_confirmed
      ? t('plant.speciesConfirmed', { name: f.species_name })
      : f.species_confidence !== null
        ? t('plant.speciesNotConfirmedPct', { name: f.species_name, pct: Math.round(f.species_confidence * 100) })
        : t('plant.speciesNotConfirmed', { name: f.species_name })
    : t('plant.unknown');
  const rows: [string, string][] = [
    [t('plant.f.status'), STATUS_LABEL[f.plant.status]],
    [t('plant.f.species'), species],
    [t('plant.f.room'), p ? p.room_name : t(f.outdoor ? 'plant.f.outdoors' : 'plant.f.notPlaced')],
    [t('plant.f.pot'), [words('potsize', f.pot_size), potSize(f), words('potmaterial', f.pot_material)].filter(Boolean).join(', ')],
    ...(f.plant_height_cm ? [[t('plant.f.height'), t('plant.cm.one', { n: size(f.plant_height_cm) })] as [string, string]] : []),
    [t('plant.f.medium'), words('medium', f.medium)],
    [t('plant.f.drainage'), words('drainage', f.drainage)],
    [t('plant.f.addedBy'), `${f.added_by.display_name}, ${formatInstantDay(f.added_at, timeZone)}`],
  ];
  if (p) {
    const height = t('plant.m', { n: num(p.canopy_height_m) });
    rows.splice(3, 0, [t('plant.f.canopy'), p.height_is_estimate ? labelledEstimate(height) : height]);
  }
  return (
    <dl class="plant-facts">
      {rows.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

type HistoryRow = { at: string; text: string; record: RecordRef };

function historyRows(care: CareEntryOut[], readings: ReadingOut[]): HistoryRow[] {
  const rows: HistoryRow[] = [
    ...care.map((c) => ({
      at: c.happened_at,
      record: c.record,
      text: t(c.approximate ? 'plant.histCareApprox' : 'plant.histCare', { what: CARE_PAST[c.kind] ?? c.kind.replace(/_/g, ' '), name: c.member.display_name }),
    })),
    ...readings.map((r) => ({
      at: r.happened_at,
      record: r.record,
      text: t('plant.histReading', { level: words('level', r.level), meaning: meaningText(r.meaning, r.check_kind), name: r.member.display_name }),
    })),
  ];
  return rows.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
}

function History({ data, actions, timeZone }: { data: PlantDetailOut; actions: CareActions; timeZone: string | undefined }): JSX.Element {
  const now = useNow();
  const rows = historyRows(data.recent_care, data.recent_readings);
  if (rows.length === 0) return <p class="hint">{t('ui.nothingRecorded')}</p>;
  return (
    <ul class="history">
      {rows.map((row) => (
        <li key={row.record.kind + row.record.id}>
          <span>
            {row.text}
            <span class="hint"> · {formatWhen(row.at, timeZone)}</span>
          </span>
          {canUndo(row.record, now) && (
            <button type="button" class="button secondary" disabled={actions.busy} onClick={() => void actions.undo(row.record)}>
              {t('ui.undo')}
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}

function Detail({ data, timeZone, reload }: { data: PlantDetailOut; timeZone: string | undefined; reload: () => void }): JSX.Element {
  const actions = useCareActions(reload);
  const f = data.facts;
  const id = f.plant.plant_id;
  const indoorRoom = data.placement && data.placement.room_kind === 'indoor' ? data.placement.room_id : null;
  return (
    <>
      <div class="plant-head">
        <Photo id={f.latest_photo_id} name={f.plant.nickname} />
        <div>
          <h1>{f.plant.nickname}</h1>
          <p class="hint">
            {STATUS_LABEL[f.plant.status]}
            {f.species_name ? ` · ${f.species_name}` : ''}
            {data.placement ? ` · ${data.placement.room_name}` : ''}
          </p>
          {f.archived && <span class="tag">{t('plant.archived')}</span>}
        </div>
      </div>
      <CareNotice actions={actions} timeZone={timeZone} />
      {data.alerts.map((alert) => (
        <AlertCard key={alert.nudge_id} alert={alert} actions={actions} timeZone={timeZone} showPlant={false} />
      ))}
      {data.items.length > 0 && (
        <>
          <h2 class="section">{t('plant.openTasks')}</h2>
          {data.items.map((item) => (
            <OccurrenceCard key={item.occurrence_id} item={item} actions={actions} showPlant={false} />
          ))}
        </>
      )}
      <h2 class="section">{t('plant.adviceNow')}</h2>
      <section class="card">
        {data.advice ? <AdviceView advice={data.advice.advice} refill={f.medium === 'clay_pebbles_reservoir'} /> : <p>{t('plant.noAdvice')}</p>}
        {data.decision && (
          <div class="decision">
            <p class="hint">
              {data.decision.is_current ? t('plant.latestDecision') : t('plant.earlierDecision', { day: formatDay(data.decision.decision.local_date) })}:
            </p>
            <p>{data.decision.decision.reason}</p>
            {data.decision.decision.question && <p>{data.decision.decision.question}</p>}
          </div>
        )}
      </section>
      {!f.archived && (
        <>
          <h2 class="section">{t('plant.logCare')}</h2>
          <section class="card">
            <QuickCare plantId={id} kinds={data.quick_care} check={data.check} actions={actions} />
          </section>
        </>
      )}
      <h2 class="section">{t('plant.light')}</h2>
      <LightSection light={data.light} plantId={id} />
      {data.standing_risks.length > 0 && (
        <>
          <h2 class="section">{t('plant.standingRisks')}</h2>
          {data.standing_risks.map((risk) => (
            <section key={risk.risk_id} class="card risk">
              <p>{risk.explanation}</p>
              <p>
                <strong>{t('plant.oneTimeFix')}</strong> {risk.fix}
                {risk.is_estimate && (
                  <>
                    {' '}
                    <span class="tag tag-estimate">{t('ui.estimate')}</span>
                  </>
                )}
              </p>
            </section>
          ))}
        </>
      )}
      <h2 class="section">{t('plant.bestSpot')}</h2>
      <section class="card">
        <p>{data.best_spot.text}</p>
        {data.best_spot.current_band && data.best_spot.current_dli !== null && (
          <p class="hint">
            {t('plant.nowBand', { band: BAND_LABEL[data.best_spot.current_band], dli: num(data.best_spot.current_dli), unit: unitDli() })}
            {data.best_spot.is_estimate && <> <span class="tag tag-estimate">{t('ui.estimate')}</span></>}
          </p>
        )}
        {data.best_spot.spots.map((option) => (
          <p key={option.place.words}>
            {t(option.place.band ? 'plant.spotLineBand' : 'plant.spotLine', {
              words: option.place.words,
              band: option.place.band ? BAND_LABEL[option.place.band] : '',
              dli: num(option.place.growing_season_dli),
              unit: unitDli(),
            })}{' '}
            <span class="tag tag-estimate">{t('ui.estimate')}</span>
            {option.place.scorch && <span class="tag tag-must">{t('plant.scorch')}</span>}
            {option.step && <span class="hint"> {option.step.text}</span>}
          </p>
        ))}
        {data.best_spot.scorch_warning && <p>{data.best_spot.scorch_warning}</p>}
        {indoorRoom !== null && (
          <Link href={`/rooms/${indoorRoom}/heatmap?plant=${id}`} class="link-row">
            {t('plant.compareSpots')}
          </Link>
        )}
      </section>
      <h2 class="section">{t('plant.careHistory')}</h2>
      <History data={data} actions={actions} timeZone={timeZone} />
      <Link href={`/plants/${id}/timeline`} class="link-row">
        {t('plant.photosTimeline')}
      </Link>
      <h2 class="section">{t('plant.facts')}</h2>
      <section class="card">
        <Facts data={data} timeZone={timeZone} />
      </section>
    </>
  );
}

export function PlantDetail({ params }: { params: Record<string, string> }): JSX.Element {
  const plantId = Number(params['id']);
  const me = useResource(getMe);
  const detail = useResource(() => getPlantDetail(plantId), [plantId]);
  return (
    <main>
      {detail.status === 'loading' && !detail.data && <Loading />}
      {detail.status === 'error' && <ErrorState error={detail.error} onRetry={detail.reload} />}
      {detail.data && <Detail data={detail.data} timeZone={me.data?.time_zone} reload={detail.reload} />}
    </main>
  );
}
