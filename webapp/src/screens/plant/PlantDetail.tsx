import type { JSX } from 'preact';
import { getMe, useImage, useResource } from '../../api';
import { useCareActions, type CareActions } from '../../care/actions';
import { AdviceView } from '../../care/AdviceView';
import { AlertCard } from '../../care/AlertCard';
import { canUndo, CareNotice } from '../../care/CareNotice';
import { getPlantDetail } from '../../care/endpoints';
import { useNow } from '../../care/hooks';
import { BAND_LABEL, CARE_PAST, MEANING_TEXT, STATUS_LABEL } from '../../care/labels';
import { OccurrenceCard } from '../../care/OccurrenceCard';
import { QuickCare } from '../../care/QuickCare';
import { formatWhen } from '../../care/time';
import type { CareEntryOut, PlantDetailOut, ReadingOut, RecordRef } from '../../care/types';
import { num } from '../../charts/scale';
import { formatDay, formatInstantDay } from '../../shell/format';
import { Link } from '../../shell/router';
import { ErrorState, Loading } from '../../ui/States';
import { LightSection } from './LightSection';
import '../../care/care.css';
import './plant.css';

const words = (text: string): string => text.replace(/_/g, ' ');

function Photo({ id, name }: { id: number | null; name: string }): JSX.Element | null {
  const image = useImage(id, 'thumbnail');
  if (id === null) return null;
  return image.url ? <img class="plant-photo" src={image.url} alt={`Latest photo of ${name}`} /> : <div class="plant-photo plant-photo-empty">{image.failed ? 'Photo unavailable' : 'Loading photo'}</div>;
}

// Sizes as typed: at most 2 decimals, no trailing zeros (14.25 stays 14.25).
const size = (value: number): string => String(Number(value.toFixed(2)));

// "18 × 16 cm" when both are known, "18 cm wide" or "16 cm deep" for one alone.
function potSize(f: PlantDetailOut['facts']): string | null {
  const w = f.pot_diameter_cm;
  const h = f.pot_height_cm;
  if (w && h) return `${size(w)} × ${size(h)} cm`;
  if (w) return `${size(w)} cm wide`;
  return h ? `${size(h)} cm deep` : null;
}

function Facts({ data, timeZone }: { data: PlantDetailOut; timeZone: string | undefined }): JSX.Element {
  const f = data.facts;
  const p = data.placement;
  const species = f.species_name
    ? f.species_confirmed
      ? `${f.species_name} (confirmed)`
      : `${f.species_name} (not confirmed${f.species_confidence !== null ? `, ${Math.round(f.species_confidence * 100)}% sure` : ''})`
    : 'Unknown';
  const rows: [string, string][] = [
    ['Status', STATUS_LABEL[f.plant.status]],
    ['Species', species],
    ['Room', p ? p.room_name : f.outdoor ? 'Outdoors' : 'Not placed'],
    ['Pot', [words(f.pot_size), potSize(f), words(f.pot_material)].filter(Boolean).join(', ')],
    ...(f.plant_height_cm ? [['Plant height', `${size(f.plant_height_cm)} cm`] as [string, string]] : []),
    ['Growing medium', words(f.medium)],
    ['Drainage', words(f.drainage)],
    ['Added by', `${f.added_by.display_name}, ${formatInstantDay(f.added_at, timeZone)}`],
  ];
  if (p) rows.splice(3, 0, ['Canopy height', `${num(p.canopy_height_m)} m${p.height_is_estimate ? ' (estimate)' : ''}`]);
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
      text: `${CARE_PAST[c.kind] ?? words(c.kind)}${c.approximate ? ' (approximately)' : ''} · ${c.member.display_name}`,
    })),
    ...readings.map((r) => ({
      at: r.happened_at,
      record: r.record,
      text: `Reading: ${words(r.level)} (${MEANING_TEXT[r.meaning]}) · ${r.member.display_name}`,
    })),
  ];
  return rows.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
}

function History({ data, actions, timeZone }: { data: PlantDetailOut; actions: CareActions; timeZone: string | undefined }): JSX.Element {
  const now = useNow();
  const rows = historyRows(data.recent_care, data.recent_readings);
  if (rows.length === 0) return <p class="hint">Nothing recorded yet.</p>;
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
              Undo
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
          {f.archived && <span class="tag">Archived</span>}
        </div>
      </div>
      <CareNotice actions={actions} timeZone={timeZone} />
      {data.alerts.map((alert) => (
        <AlertCard key={alert.nudge_id} alert={alert} actions={actions} timeZone={timeZone} showPlant={false} />
      ))}
      {data.items.length > 0 && (
        <>
          <h2 class="section">Open tasks</h2>
          {data.items.map((item) => (
            <OccurrenceCard key={item.occurrence_id} item={item} actions={actions} showPlant={false} />
          ))}
        </>
      )}
      <h2 class="section">Advice now</h2>
      <section class="card">
        {data.advice ? <AdviceView advice={data.advice.advice} /> : <p>An archived plant gets no care advice.</p>}
        {data.decision && (
          <div class="decision">
            <p class="hint">
              {data.decision.is_current ? 'Latest decision' : `Decision from an earlier day (${formatDay(data.decision.decision.local_date)})`}:
            </p>
            <p>{data.decision.decision.reason}</p>
            {data.decision.decision.question && <p>{data.decision.decision.question}</p>}
          </div>
        )}
      </section>
      {!f.archived && (
        <>
          <h2 class="section">Log care</h2>
          <section class="card">
            <QuickCare plantId={id} kinds={data.quick_care} check={data.check} actions={actions} />
          </section>
        </>
      )}
      <h2 class="section">Light</h2>
      <LightSection light={data.light} plantId={id} />
      {data.standing_risks.length > 0 && (
        <>
          <h2 class="section">Standing risks</h2>
          {data.standing_risks.map((risk) => (
            <section key={risk.risk_id} class="card risk">
              <p>{risk.explanation}</p>
              <p>
                <strong>One-time fix:</strong> {risk.fix}
                {risk.is_estimate && (
                  <>
                    {' '}
                    <span class="tag tag-estimate">Estimate</span>
                  </>
                )}
              </p>
            </section>
          ))}
        </>
      )}
      <h2 class="section">Best spot</h2>
      <section class="card">
        <p>{data.best_spot.text}</p>
        {data.best_spot.current_band && data.best_spot.current_dli !== null && (
          <p class="hint">
            Now: {BAND_LABEL[data.best_spot.current_band]}, about {num(data.best_spot.current_dli)} mol/m²/day
            {data.best_spot.is_estimate && <> <span class="tag tag-estimate">Estimate</span></>}
          </p>
        )}
        {data.best_spot.spots.map((option) => (
          <p key={option.place.words}>
            {option.place.words}
            {option.place.band ? `: ${BAND_LABEL[option.place.band]}` : ''}, about {num(option.place.growing_season_dli)} mol/m²/day{' '}
            <span class="tag tag-estimate">Estimate</span>
            {option.place.scorch && <span class="tag tag-must">Scorch risk</span>}
            {option.step && <span class="hint"> {option.step.text}</span>}
          </p>
        ))}
        {data.best_spot.scorch_warning && <p>{data.best_spot.scorch_warning}</p>}
        {indoorRoom !== null && (
          <Link href={`/rooms/${indoorRoom}/heatmap?plant=${id}`} class="link-row">
            Compare spots on the light map ›
          </Link>
        )}
      </section>
      <h2 class="section">Care history</h2>
      <History data={data} actions={actions} timeZone={timeZone} />
      <Link href={`/plants/${id}/timeline`} class="link-row">
        Photos and timeline ›
      </Link>
      <h2 class="section">Facts</h2>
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
