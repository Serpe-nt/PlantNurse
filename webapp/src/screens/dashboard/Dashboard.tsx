import type { JSX } from 'preact';
import { getMe, useResource } from '../../api';
import { useCareActions } from '../../care/actions';
import { CareNotice } from '../../care/CareNotice';
import { getDashboard } from '../../care/endpoints';
import { AlertCard } from '../../care/AlertCard';
import { ATTENTION_LABEL, KIND_LABEL, STATUS_LABEL } from '../../care/labels';
import { OccurrenceCard } from '../../care/OccurrenceCard';
import { weekdayName } from '../../care/time';
import type { DashboardOut, UpcomingOut, WeatherLineOut } from '../../care/types';
import { getRooms } from '../../editor/api';
import { formatDay, plural } from '../../shell/format';
import { Link } from '../../shell/router';
import { ListRow } from '../../ui/ListRow';
import { ErrorState, Loading } from '../../ui/States';
import '../../care/care.css';
import './dashboard.css';

const CONDITION = { clear: 'Clear', partly_cloudy: 'Partly cloudy', overcast: 'Overcast' } as const;

/** "Nothing to do today. Next care day: Thursday (6 plants)." (web-api.md 10.11 rule 4) */
export function emptyDueText(upcoming: UpcomingOut): string {
  return upcoming.next_care_day
    ? `Nothing to do today. Next care day: ${weekdayName(upcoming.next_care_day)} (${plural(upcoming.next_care_day_plant_count, 'plant')}).`
    : 'Nothing to do today.';
}

function Weather({ line }: { line: WeatherLineOut }): JSX.Element {
  const w = line.summary;
  if (line.state !== 'ready' || !w) return <p class="hint">Weather is not available right now.</p>;
  return (
    <p class="weather">
      {CONDITION[w.condition]}, {Math.round(w.min_temperature_c)} to {Math.round(w.max_temperature_c)} °C
      {w.precipitation_mm > 0 ? `, ${w.precipitation_mm.toFixed(1)} mm rain` : ''}{' '}
      <span class="tag">{w.is_forecast ? 'Forecast' : 'Measured'}</span>
    </p>
  );
}

function UpcomingStrip({ upcoming }: { upcoming: UpcomingOut }): JSX.Element {
  return (
    <>
      <ol class="strip" aria-label="Next two weeks">
        {upcoming.days.map((day) => (
          <li key={day.day} class={'strip-day' + (day.is_care_day ? ' strip-care' : '')}>
            <span class="strip-date">{formatDay(day.day)}</span>
            <span class="strip-count">{day.is_care_day ? plural(day.plant_ids.length, 'plant') : 'no care'}</span>
          </li>
        ))}
      </ol>
      {upcoming.per_plant.length > 0 && (
        <details class="per-plant">
          <summary>Next care for each plant</summary>
          <ul>
            {upcoming.per_plant.map((p) => (
              <li key={p.plant.plant_id}>
                <Link href={`/plants/${p.plant.plant_id}`}>{p.plant.nickname}</Link>:{' '}
                {p.next_on && p.next_kind ? (
                  <>
                    {KIND_LABEL[p.next_kind]}, {formatDay(p.next_on)} {p.is_estimate && <span class="tag tag-estimate">Estimate</span>}
                  </>
                ) : (
                  'nothing planned'
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function Body({ data, timeZone, reload }: { data: DashboardOut; timeZone: string | undefined; reload: () => void }): JSX.Element {
  const actions = useCareActions(reload);
  const rooms = useResource(getRooms);
  const indoor = rooms.data?.rooms.filter((r) => r.kind !== 'outdoor') ?? [];
  return (
    <>
      <CareNotice actions={actions} timeZone={timeZone} />
      {data.alerts.map((alert) => (
        <AlertCard key={alert.nudge_id} alert={alert} actions={actions} timeZone={timeZone} />
      ))}
      <Weather line={data.weather} />
      <h2 class="section">Due now</h2>
      {data.due.length === 0 ? (
        <p class="card">{emptyDueText(data.upcoming)}</p>
      ) : (
        data.due.map((item) => <OccurrenceCard key={item.occurrence_id} item={item} actions={actions} />)
      )}
      <h2 class="section">Coming up</h2>
      <UpcomingStrip upcoming={data.upcoming} />
      {data.attention.length > 0 && (
        <>
          <h2 class="section">Needs attention</h2>
          <div class="list">
            {data.attention.map((a) => (
              <ListRow
                key={a.plant.plant_id}
                title={`${a.rank}. ${a.plant.nickname}`}
                subtitle={(a.reasons.length > 0 ? a.reasons.map((r) => ATTENTION_LABEL[r]) : [STATUS_LABEL[a.plant.status]]).join(' · ')}
                href={`/plants/${a.plant.plant_id}`}
                trailing="›"
              />
            ))}
          </div>
        </>
      )}
      {indoor.length > 0 && (
        <>
          <h2 class="section">Light maps</h2>
          <div class="list">
            {indoor.map((r) => (
              <ListRow key={r.room_id} title={r.name} subtitle="Where is the light good?" href={`/rooms/${r.room_id}/heatmap`} trailing="›" />
            ))}
          </div>
        </>
      )}
    </>
  );
}

export function Dashboard(): JSX.Element {
  const me = useResource(getMe);
  const dash = useResource(getDashboard);
  return (
    <main>
      <h1>Today</h1>
      {dash.data && <p class="hint">{formatDay(dash.data.today)}</p>}
      {dash.status === 'loading' && !dash.data && <Loading />}
      {dash.status === 'error' && <ErrorState error={dash.error} onRetry={dash.reload} />}
      {dash.data && <Body data={dash.data} timeZone={me.data?.time_zone} reload={dash.reload} />}
      <p>
        <Link href="/" class="link-row">Home</Link>
      </p>
    </main>
  );
}
