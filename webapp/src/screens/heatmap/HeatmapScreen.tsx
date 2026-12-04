import type { JSX } from 'preact';
import { useMemo, useState } from 'preact/hooks';
import { getMe, useResource } from '../../api';
import { getPlants } from '../../care/endpoints';
import { UNAVAILABLE_TEXT } from '../../care/labels';
import { monthName } from '../../care/time';
import type { HeatmapOut, HeatmapSpotOut } from '../../care/types';
import { Attribution } from '../../charts/Attribution';
import { HeatmapCanvas } from '../../charts/HeatmapCanvas';
import { HEATMAP_NOTE, visibleSpots } from '../../charts/heatmap';
import { Legend, ShapeKey } from '../../charts/Legend';
import { getRoom } from '../../editor/api';
import type { RoomOut } from '../../editor/types';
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
  room: RoomOut | null;
  month: number;
  names: ReadonlyMap<number, string>;
  pickedName: string | null;
}

function MapView({ data, room, month, names, pickedName }: MapProps): JSX.Element {
  const [height, setHeight] = useState<number>(data.heights_m.includes(0.8) ? 0.8 : (data.heights_m[0] ?? 0.8));
  const [picked, setPicked] = useState<string | null>(null);
  const spots = useMemo(() => visibleSpots(data.spots, height), [data.spots, height]);
  const sorted = useMemo(() => [...spots].sort((a, b) => (b.dli_level[month - 1] ?? 0) - (a.dli_level[month - 1] ?? 0)), [spots, month]);
  const say = (spot: HeatmapSpotOut): string => describeSpot(spot, month, data, room, names, pickedName);
  const chosen = spots.find((s) => s.spot_id === picked) ?? null;
  return (
    <>
      <div class="heat-controls">
        <div role="group" aria-label="Canopy height for wall and plant spots">
          <span class="hint">Canopy height (wall and plant spots; sill spots stay)</span>
          <div class="segmented">
            {data.heights_m.map((h) => (
              <button key={h} type="button" aria-pressed={h === height} onClick={() => setHeight(h)}>
                {h} m
              </button>
            ))}
          </div>
        </div>
      </div>
      {data.stale && <p class="card">A newer light map is being prepared. This one is the previous result.</p>}
      {data.selection === 'species_unknown' && (
        <p class="card">The species of {pickedName ?? 'this plant'} is unknown, so spots cannot be matched to its light needs.</p>
      )}
      {room ? (
        <HeatmapCanvas
          room={room}
          spots={spots}
          month={month}
          selectedSpotId={picked}
          current={data.selected_plant_position}
          label={`Light map of ${room.name} for ${monthName(month, 'long')}: ${spots.length} spots, listed below`}
          onSelect={(spot) => setPicked(spot?.spot_id ?? null)}
        />
      ) : (
        <p class="hint">The room plan is not available; the spots are listed below.</p>
      )}
      <ShapeKey />
      {chosen && (
        <section class="card spot-detail" aria-live="polite">
          {say(chosen)}
        </section>
      )}
      <Legend legend={data.legend} />
      <p class="hint">{HEATMAP_NOTE}</p>
      <details>
        <summary class="link-row">All {spots.length} spots in words</summary>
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
      <h1>Light map{room.data ? `: ${room.data.name}` : ''}</h1>
      <div class="heat-controls">
        <label>
          Find a spot for
          <select value={plantId ?? ''} onChange={(e) => setPlantId(e.currentTarget.value ? Number(e.currentTarget.value) : null)}>
            <option value="">No plant picked</option>
            {choices.map((p) => (
              <option key={p.plant.plant_id} value={p.plant.plant_id} selected={p.plant.plant_id === plantId}>
                {p.plant.nickname}
                {p.room_name ? ` (${p.room_name})` : ''}
              </option>
            ))}
          </select>
        </label>
        <label>
          Month: {monthName(month, 'long')}
          <input type="range" min={1} max={12} step={1} value={month} onInput={(e) => setMonth(Number(e.currentTarget.value))} aria-label="Month" />
        </label>
      </div>
      {state.kind === 'loading' && <Loading />}
      {state.kind === 'preparing' && (
        <div class="state" role="status" aria-live="polite">
          <span class="spinner" aria-hidden="true" />
          <p class="state-title">Light map is being prepared</p>
          <p class="state-hint">This can take a minute. It appears here by itself.</p>
        </div>
      )}
      {state.kind === 'timeout' && (
        <EmptyState title="The light map is taking longer than expected" hint="It may still be on its way.">
          <button type="button" class="button" onClick={retry}>
            Try again
          </button>
        </EmptyState>
      )}
      {state.kind === 'unavailable' && <EmptyState title="No light map yet" hint={UNAVAILABLE_TEXT[state.reason ?? ''] ?? 'Try again later.'} />}
      {state.kind === 'error' &&
        (isOutdoorRefusal(state.error) ? (
          <EmptyState title="No light map for this room" hint="Light maps are for indoor rooms." />
        ) : (
          <ErrorState error={state.error} onRetry={retry} />
        ))}
      {state.kind === 'ready' && <MapView data={state.data} room={room.data} month={month} names={names} pickedName={pickedName} />}
      <Attribution />
      <p>
        <Link href={`/rooms/${roomId}`} class="link-row">Back to the room</Link>
      </p>
    </main>
  );
}
