// Test builders: responses as the server returns them. Imported by tests only, so it is not in the bundle.
import { render, type ComponentChild } from 'preact';
import { act } from 'preact/test-utils';
import type {
  AdviceOut, DashboardOut, GuardedAdvice, HeatmapOut, HeatmapSpotOut, LegendBin, MonthlyLightOut, OccurrenceItem,
  PlantDetailOut, ResponseOption,
} from './types';

const hosts: HTMLElement[] = [];
export const flush = (): Promise<void> => act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
/** Render a screen and let its first requests settle. */
export async function mount(ui: ComponentChild): Promise<HTMLElement> {
  const host = document.createElement('div');
  document.body.append(host);
  hosts.push(host);
  await act(() => render(ui, host));
  await flush();
  await flush();
  return host;
}
export function unmountAll(): void {
  for (const host of hosts.splice(0)) {
    render(null, host);
    host.remove();
  }
}
export const button = (host: HTMLElement, text: string): HTMLButtonElement => {
  const found = [...host.querySelectorAll('button')].find((b) => b.textContent?.trim() === text);
  if (!found) throw new Error('no button "' + text + '" in: ' + host.textContent);
  return found;
};
export const click = async (el: Element): Promise<void> => {
  await act(() => (el as HTMLElement).click());
  await flush();
  await flush();
};

export const plantRef = (id = 21, nickname = 'Fern') => ({ plant_id: id, nickname, status: 'healthy' as const });
export const ada = { member_id: 7, display_name: 'Ada' };
export const anna = { member_id: 9, display_name: 'Anna' };

export const watered: ResponseOption = { response: 'watered', label: 'Watered', check_kind: null, level: null, observation: null };
export const notYetMoist: ResponseOption = {
  response: 'reading', label: 'Not yet: still moist', check_kind: 'top_2cm', level: 'still_moist', observation: null,
};
export const notYetWet: ResponseOption = { ...notYetMoist, label: 'Not yet: wet', level: 'wet' };
export const done: ResponseOption = { response: 'done', label: 'Done', check_kind: null, level: null, observation: null };

export function item(over: Partial<OccurrenceItem> = {}): OccurrenceItem {
  return {
    occurrence_id: 101, plant: plantRef(), room_id: 3, room_name: 'Living room', kind: 'water', origin: 'decision', state: 'open',
    due_on: '2026-12-01', earliest_on: '2026-11-30', latest_on: '2026-12-03', must_do: false, overdue: false,
    care_state_revision: 4, responses: [watered, notYetMoist, notYetWet], snooze_to: '2026-12-02', can_claim: true,
    can_release_claim: false, claim: null, hint: null, ...over,
  };
}

export function advice(over: Partial<GuardedAdvice> = {}): GuardedAdvice {
  return {
    plant_id: 21, computed_at: '2026-12-01T07:00:00Z', care_state_revision: 4, action: 'water', next_on: '2026-12-04',
    amount_ml: null, amount_range_ml: [400, 650], technique: 'Soak and drain.', check_kind: null, feed: 'half', holds: [],
    evidence: [{ kind: 'reading', summary: 'Soil reported dry today at 07:55 by Anna', happened_at: '2026-12-01T06:55:00Z', member_id: 9, is_estimate: false, record_ref: 'reading:5' }],
    estimates: [{ kind: 'estimate', summary: 'Probably dry by Thursday', happened_at: null, member_id: null, is_estimate: true, record_ref: null }],
    estimate_flags: ['unreviewed_profile'], alerts: [], ...over,
  };
}

export const adviceOut = (over: Partial<GuardedAdvice> = {}): AdviceOut => ({ advice: advice(over), members: [anna] });

export function dashboard(over: Partial<DashboardOut> = {}): DashboardOut {
  return {
    today: '2026-12-01',
    due: [item()],
    upcoming: {
      next_care_day: '2026-12-03', next_care_day_plant_count: 6, per_plant: [
        { plant: plantRef(21, 'Fern'), next_kind: 'water', next_on: '2026-12-03', is_estimate: true },
      ],
      days: [
        { day: '2026-12-01', is_care_day: true, plant_ids: [21], occurrence_ids: [101] },
        { day: '2026-12-02', is_care_day: false, plant_ids: [], occurrence_ids: [] },
      ],
    },
    weather: {
      state: 'ready', reason: null, summary: {
        local_date: '2026-12-01', condition: 'overcast', mean_daytime_cloud_cover: 90, max_temperature_c: 6.2, min_temperature_c: 1.1,
        precipitation_mm: 0, low_light_day: true, global_light_ratio: 0.5, is_forecast: true,
      },
    },
    attention: [{ plant: { ...plantRef(22, 'Orchid'), status: 'stressed' }, rank: 1, reasons: ['stressed', 'overdue'] }],
    alerts: [], ...over,
  };
}

export function detail(over: Partial<PlantDetailOut> = {}): PlantDetailOut {
  return {
    facts: {
      plant: plantRef(), species_key: 'nephrolepis', species_name: 'Boston fern', species_confidence: 0.82, species_confirmed: false,
      medium: 'soil', pot_size: 'medium', pot_diameter_cm: 14, pot_height_cm: null, pot_material: 'plastic', drainage: 'yes', saucer: true, plant_height_cm: null, near_radiator: false,
      outdoor: false, rain_exposed: false, new_to_home_on: null, added_by: ada, added_at: '2026-10-01T10:00:00Z', archived: false,
      revision: 3, care_state_revision: 4, latest_photo_id: 55,
    },
    placement: {
      room_id: 3, room_name: 'Living room', room_kind: 'indoor', x_m: 1, y_m: 1, canopy_height_m: 0.4, height_preset: 'floor',
      height_source: 'default', height_is_estimate: true, canopy_width_m: 0.3, window_id: null, spot_distance: null, spot_side: null,
      effective_from: '2026-10-01T10:00:00Z',
    },
    light: {
      state: 'ready', reason: null, band: 'low', scorch: true, basis_dli: 4.2, light_class: 'medium', sun_tolerance: 'low',
      thresholds: { survival: 2.5, good_growth: 6 }, thresholds_are_estimate: true, height_is_estimate: true,
    },
    standing_risks: [{ risk_id: 1, kind: 'no_drainage', explanation: 'The pot has no drainage hole.', fix: 'Move it to a pot with holes.', is_estimate: false }],
    best_spot: {
      outcome: 'move', text: 'A brighter spot is available.', current_band: 'low', current_dli: 4.2,
      spots: [{ place: { room_id: 3, words: 'Living room: on the sill of the east window', band: 'good', growing_season_dli: 7.1, scorch: false }, step: { text: 'First 7 days halfway, then the final spot.' } }],
      scorch_warning: null, unavailable_reason: null, is_estimate: true,
    },
    advice: adviceOut(), items: [item()],
    recent_care: [{
      record: { kind: 'care', id: 9, recorded_at: '2026-11-28T08:00:00Z', undo_until: null }, kind: 'water', happened_at: '2026-11-28T08:00:00Z',
      approximate: false, origin: 'app', member: anna, recorded_by: anna, occurrence_id: null, amount_ml: null, strength: null, check_result: null,
    }],
    recent_readings: [],
    decision: { decision: { local_date: '2026-12-01', made_at: '2026-12-01T06:00:00Z', action: 'water', reason: 'Dry by the last reading.', question: null }, is_current: true },
    check: {
      check_kind: 'finger_depth', short: 'A finger deep', question: 'Push a finger into the soil, a third of the way down.', method_hint: 'Top third of the pot.',
      note: null, answers: [
        { level: 'dry', meaning: 'ready', label: 'Dry', not_yet_label: null },
        { level: 'moist', meaning: 'not_ready', label: 'Moist', not_yet_label: 'Not yet: moist' },
        { level: 'wet', meaning: 'veto', label: 'Wet', not_yet_label: 'Not yet: wet' },
      ],
    },
    quick_care: ['water', 'feed', 'mist', 'rotate', 'clean_leaves'], alerts: [], ...over,
  };
}

export function monthly(over: Partial<MonthlyLightOut> = {}): MonthlyLightOut {
  const dli = [1.2, 2.0, 3.5, 5.0, 6.8, 7.5, 7.2, 6.0, 4.1, 2.8, 1.5, 1.0];
  return {
    state: 'ready', reason: null, current_month: 12, light_class: 'medium',
    months: dli.map((v, i) => ({ month: i + 1, dli_level: v, dli_tilted: v * 1.3, sun_hours: i % 3 })),
    thresholds: { survival: 2.5, good_growth: 6 }, thresholds_are_estimate: false, height_is_estimate: false, ...over,
  };
}

export const LEGEND: LegendBin[] = [
  { index: 0, min_dli: 0, max_dli: 1.5, label: 'Under 1.5 mol/m²/day · too dark for most plants', reaches: null },
  { index: 1, min_dli: 1.5, max_dli: 3, label: '1.5–3 · low-light plants', reaches: 'low_light' },
  { index: 2, min_dli: 3, max_dli: 6, label: '3–6 · medium-light plants', reaches: 'medium' },
  { index: 3, min_dli: 6, max_dli: 10, label: '6–10 · bright indirect light', reaches: 'bright_indirect' },
  { index: 4, min_dli: 10, max_dli: 15, label: '10–15 · some direct sun', reaches: 'some_direct_sun' },
  { index: 5, min_dli: 15, max_dli: null, label: '15+ · full sun', reaches: 'full_sun' },
];

export function spot(over: Partial<HeatmapSpotOut> = {}): HeatmapSpotOut {
  return {
    spot_id: '0', kind: 'sill', x_m: 1, y_m: 4, height_m: 1, window_id: 11, plant_id: null,
    dli_level: Array.from({ length: 12 }, () => 7), sun_hours: Array.from({ length: 12 }, () => 3),
    bins: Array.from({ length: 12 }, () => 3), suitable: null, ...over,
  };
}

export function heatmap(over: Partial<HeatmapOut> = {}): HeatmapOut {
  return {
    state: 'ready', stale: false, room_id: 3, computed_at: '2026-12-01T05:00:00Z', heights_m: [0.3, 0.8, 1.2],
    spots: [
      spot({ spot_id: '0', kind: 'sill', height_m: 1 }),
      spot({ spot_id: '1', kind: 'wall_band', x_m: 2, y_m: 3.5, height_m: 0.3, window_id: null }),
      spot({ spot_id: '2', kind: 'wall_band', x_m: 3, y_m: 3.5, height_m: 0.8, window_id: null }),
      spot({ spot_id: '3', kind: 'plant', x_m: 1, y_m: 1, height_m: 1.2, window_id: null, plant_id: 21 }),
    ],
    legend: LEGEND, selected_plant_id: null, selection: 'none', selected_plant_position: null, ...over,
  };
}
