import type { JSX } from 'preact';
import { useMemo, useState } from 'preact/hooks';
import { getMe, useResource, type Resource } from '../../api';
import { getPlants } from '../../care/endpoints';
import { UNAVAILABLE_TEXT } from '../../care/labels';
import { monthName } from '../../care/time';
import type { HeatmapOut, HeatmapSpotOut } from '../../care/types';
import { Attribution } from '../../charts/Attribution';
import { HeatmapCanvas } from '../../charts/HeatmapCanvas';
import { visibleSpots } from '../../charts/heatmap';
import { Legend, ShapeKey } from '../../charts/Legend';
import { getRoom } from '../../editor/api';
import type { RoomOut } from '../../editor/types';
import { fmtNum, t } from '../../i18n';
import { Link } from '../../shell/router';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import { describeSpot } from './describe';
import { isOutdoorRefusal, useHeatmap } from './poll';
import '../../care/care.css';
import '../../charts/charts.css';

const monthOf = (day: string | undefined): number => Number(day?.slice(5, 7)) || new Date().getMonth() + 1;

function initialPlant(): number | null {
  const value = Number(new URLSearchParams(location.search).get('plant'));
  return Number.isInteger(value) && value > 0 ? value : null;
}

interface MapProps {
  data: HeatmapOut;
  room: Resource<RoomOut>;
  month: number;
  names: ReadonlyMap<number, string>;
  pickedName: string | null;
}

function MapView({ data, room, month, names, pickedName }: MapProps): JSX.Element {
  const [height, setHeight] = useState<number>(data.heights_m.includes(0.8) ? 0.8 : (data.heights_m[0] ?? 0.8));
  // spot_id is an index into one result, so a pick belongs to the result it was made on.
  const [pick, setPick] = useState<{ id: string; data: HeatmapOut } | null>(null);
  const picked = pick !== null && pick.data === data ? pick.id : null;
  const setPicked = (id: string | null): void => setPick(id === null ? null : { id, data });
  const spots = useMemo(() => visibleSpots(data.spots, height), [data.spots, height]);
  const sorted = useMemo(() => [...spots].sort((a, b) => (b.dli_level[month - 1] ?? 0) - (a.dli_level[month - 1] ?? 0)), [spots, month]);
  const say = (spot: HeatmapSpotOut): string => describeSpot(spot, month, data, room.data, names, pickedName);
  const chosen = spots.find((s) => s.spot_id === picked) ?? null;
  return (
    <>
      <div class="heat-controls">
        <div role="group" aria-label={t('heat.heightGroup')}>
          <span class="hint">{t('heat.heightHint')}</span>
          <div class="segmented">
            {data.heights_m.map((h) => (
              <button key={h} type="button" aria-pressed={h === height} onClick={() => setHeight(h)}>
                {fmtNum(h)} {t('unit.m')}
              </button>
            ))}
          </div>
        </div>
      </div>
      {data.stale && <p class="card">{t('heat.stale')}</p>}
      {data.selection === 'species_unknown' && (
        <p class="card">{pickedName !== null ? t('heat.speciesUnknownNamed', { name: pickedName }) : t('heat.speciesUnknownThis')}</p>
      )}
      {room.data ? (
        <HeatmapCanvas
          room={room.data}
          spots={spots}
          month={month}
          selectedSpotId={picked}
          current={data.selected_plant_position}
          label={t('heat.aria', { room: room.data.name, month: monthName(month, 'long'), count: spots.length })}
          onSelect={(spot) => setPicked(spot?.spot_id ?? null)}
        />
      ) : room.status === 'loading' ? (
        <Loading />
      ) : room.status === 'error' ? (
        <ErrorState error={room.error} onRetry={room.reload} />
      ) : (
        <p class="hint">{t('heat.noPlan')}</p>
      )}
      <ShapeKey />
      {chosen && (
        <section class="card spot-detail" aria-live="polite">
          {say(chosen)}
        </section>
      )}
      <Legend legend={data.legend} />
      <p class="hint">{t('heat.note')}</p>
      <details>
        <summary class="link-row">{t('heat.allSpots', { count: spots.length })}</summary>
        <ul class="spot-list">
          {sorted.map((spot) => (
            <li key={spot.spot_id}>
              <button type="button" class="row" onClick={() => setPicked(spot.spot_id)}>
                {say(spot)}
              </button>
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

export function HeatmapScreen({ params }: { params: Record<string, string> }): JSX.Element {
  const roomId = Number(params['id']);
  const [plantId, setPlantId] = useState<number | null>(initialPlant);
  const [picked, setMonth] = useState<number | null>(null);
  const me = useResource(getMe);
  const room = useResource(() => getRoom(roomId), [roomId]);
  const plants = useResource(getPlants);
  const { state, retry } = useHeatmap(roomId, plantId);
  const month = picked ?? monthOf(me.data?.today);
  const names = useMemo(() => new Map((plants.data?.plants ?? []).map((p) => [p.plant.plant_id, p.plant.nickname])), [plants.data]);
  const pickedName = plantId !== null ? (names.get(plantId) ?? null) : null;
  const choices = (plants.data?.plants ?? []).filter((p) => !p.outdoor);
  return (
    <main>
      <h1>{room.data ? t('heat.titleRoom', { name: room.data.name }) : t('heat.title')}</h1>
      <div class="heat-controls">
        <label>
          {t('heat.findSpot')}
          <select value={plantId ?? ''} onChange={(e) => setPlantId(e.currentTarget.value ? Number(e.currentTarget.value) : null)}>
            <option value="">{t('heat.noPlant')}</option>
            {choices.map((p) => (
              <option key={p.plant.plant_id} value={p.plant.plant_id} selected={p.plant.plant_id === plantId}>
                {p.plant.nickname}
                {p.room_name ? ` (${p.room_name})` : ''}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t('heat.month', { month: monthName(month, 'long') })}
          <input type="range" min={1} max={12} step={1} value={month} onInput={(e) => setMonth(Number(e.currentTarget.value))} aria-label={t('ui.month')} aria-valuetext={monthName(month, 'long')} />
        </label>
      </div>
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'preparing' && (
        <div class="state" role="status" aria-live="polite">
          <span class="spinner" aria-hidden="true" />
          <p class="state-title">{t('heat.preparing')}</p>
          <p class="state-hint">{t('heat.preparingHint')}</p>
        </div>
      )}
      {state.kind === 'timeout' && (
        <EmptyState title={t('heat.slow')} hint={t('heat.slowHint')}>
          <button type="button" class="button" onClick={retry}>
            {t('ui.tryAgain')}
          </button>
        </EmptyState>
      )}
      {state.kind === 'unavailable' && <EmptyState title={t('heat.none')} hint={UNAVAILABLE_TEXT[state.reason ?? ''] ?? t('ui.tryLater')} />}
      {state.kind === 'error' &&
        (isOutdoorRefusal(state.error) ? (
          <EmptyState title={t('heat.noneOutdoor')} hint={t('heat.noneOutdoorHint')} />
        ) : (
          <ErrorState error={state.error} onRetry={retry} />
        ))}
      {state.kind === 'ready' && <MapView data={state.data} room={room} month={month} names={names} pickedName={pickedName} />}
      <Attribution />
      <p>
        <Link href={`/rooms/${roomId}`} class="link-row">{t('ui.backToRoom')}</Link>
      </p>
    </main>
  );
}
