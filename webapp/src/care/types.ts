// JSON shapes of docs/contracts/web-api.md sections 9 and 10.5-10.23. Every key is always present; absent
// values are null. Enums are the string values of domain.md section 2.
import type { MemberRef } from '../api';

export type { MemberRef };

export type PlantStatus = 'healthy' | 'stressed' | 'critical';
export type TaskKind =
  | 'water' | 'check' | 'refill' | 'reservoir_check' | 'water_change' | 'flush' | 'rotate' | 'clean_leaves'
  | 'feed' | 'mist' | 'humidity_care' | 'pest_check' | 'repot_check' | 'follow_up' | 'rescue_checkpoint'
  | 'pest_treatment' | 'pest_inspection' | 'isolate' | 'set_traps' | 'photo_request' | 'intake_question'
  | 'risk_fix' | 'seasonal_advice';
export type TaskResponse =
  | 'watered' | 'reading' | 'done' | 'nothing_found' | 'found_something' | 'observed' | 'photo_sent'
  | 'not_now' | 'answered' | 'acknowledged';
export type CareKind =
  | 'water' | 'feed' | 'mist' | 'rotate' | 'clean_leaves' | 'repot' | 'pest_check' | 'pest_treatment' | 'refill'
  | 'water_change' | 'flush' | 'humidity_care' | 'isolate' | 'set_traps';
export type ReadingMeaning = 'ready' | 'not_ready' | 'veto';
export type ClaimState = 'active' | 'expired_unconfirmed' | 'released';
export type LightBand = 'too_dark' | 'low' | 'good' | 'very_bright';
export type LightClass = 'low_light' | 'medium' | 'bright_indirect' | 'some_direct_sun' | 'full_sun';
export type UnavailableReason =
  | 'no_location' | 'no_placement' | 'not_computed' | 'computing' | 'service_unavailable' | 'outdoor';

export interface PlantRef {
  plant_id: number;
  nickname: string;
  status: PlantStatus;
}

export interface ResponseOption {
  response: TaskResponse;
  label: string;
  check_kind: string | null;
  level: string | null;
  observation: string | null;
}

export interface ClaimView {
  claimant: MemberRef;
  state: ClaimState;
  expires_at: string;
}

export interface OccurrenceItem {
  occurrence_id: number;
  plant: PlantRef;
  room_id: number | null;
  room_name: string | null;
  kind: TaskKind;
  origin: string;
  state: 'open' | 'snoozed';
  due_on: string;
  earliest_on: string;
  latest_on: string;
  must_do: boolean;
  overdue: boolean;
  care_state_revision: number;
  responses: ResponseOption[];
  snooze_to: string | null;
  can_claim: boolean;
  can_release_claim: boolean;
  claim: ClaimView | null;
  hint: 'send_in_chat' | 'answer_in_chat' | null;
}

export interface RecordRef {
  kind: 'care' | 'reading' | 'growth';
  id: number;
  recorded_at: string;
  undo_until: string | null;
}

export interface PlantStateOut {
  plant_id: number;
  care_state_revision: number;
  items: OccurrenceItem[];
}

export interface Evidence {
  kind: string;
  summary: string; // display-ready English built by the engine
  happened_at: string | null;
  member_id: number | null;
  is_estimate: boolean;
  record_ref: string | null;
}

export interface Hold {
  kind: 'water' | 'feed';
  reason: string;
  evidence: Evidence[];
}

export interface GuardedAdvice {
  plant_id: number;
  computed_at: string;
  care_state_revision: number;
  action: 'water' | 'check_first' | 'skip' | 'alert';
  next_on: string | null;
  amount_ml: number | null;
  amount_range_ml: [number, number] | null;
  technique: string | null;
  check_kind: string | null;
  feed: 'full' | 'half' | 'held';
  holds: Hold[];
  evidence: Evidence[];
  estimates: Evidence[];
  estimate_flags: string[];
  alerts: { kind: 'urgent' | 'pest'; summary: string }[];
}

export interface AdviceOut {
  advice: GuardedAdvice;
  members: MemberRef[];
}

export interface AlertOut {
  nudge_id: number;
  kind: 'frost' | 'heat' | 'gust' | 'overdue_trouble' | 'pests_nearby';
  plant: PlantRef | null;
  raised_at: string;
  acknowledged_at: string | null;
  acknowledged_by: MemberRef | null;
}

// -- dashboard (10.11)
export interface UpcomingDay {
  day: string;
  is_care_day: boolean;
  plant_ids: number[];
  occurrence_ids: number[];
}
export interface UpcomingPlantOut {
  plant: PlantRef;
  next_kind: TaskKind | null;
  next_on: string | null;
  is_estimate: boolean;
}
export interface UpcomingOut {
  next_care_day: string | null;
  next_care_day_plant_count: number;
  per_plant: UpcomingPlantOut[];
  days: UpcomingDay[];
}
export interface WeatherSummary {
  local_date: string;
  condition: 'clear' | 'partly_cloudy' | 'overcast';
  mean_daytime_cloud_cover: number;
  max_temperature_c: number;
  min_temperature_c: number;
  precipitation_mm: number;
  low_light_day: boolean | null;
  global_light_ratio: number | null;
  is_forecast: boolean;
}
export interface WeatherLineOut {
  state: 'ready' | 'not_available';
  summary: WeatherSummary | null;
  reason: UnavailableReason | null;
}
export interface AttentionOut {
  plant: PlantRef;
  rank: number;
  reasons: ('critical' | 'stressed' | 'overdue' | 'urgent_alert' | 'risk')[];
}
export interface DashboardOut {
  today: string;
  due: OccurrenceItem[];
  upcoming: UpcomingOut;
  weather: WeatherLineOut;
  attention: AttentionOut[];
  alerts: AlertOut[];
}

// -- plant detail (10.12)
export interface PlantFactsOut {
  plant: PlantRef;
  species_key: string | null;
  species_name: string | null;
  species_confidence: number | null;
  species_confirmed: boolean;
  medium: string;
  pot_size: string;
  pot_diameter_cm: number | null;
  pot_height_cm: number | null;
  pot_material: string;
  drainage: string;
  saucer: boolean | null;
  plant_height_cm: number | null;
  near_radiator: boolean;
  outdoor: boolean;
  rain_exposed: boolean;
  new_to_home_on: string | null;
  added_by: MemberRef;
  added_at: string;
  archived: boolean;
  revision: number;
  care_state_revision: number;
  latest_photo_id: number | null;
}
export interface PlacementOut {
  room_id: number;
  room_name: string;
  room_kind: 'indoor' | 'outdoor';
  x_m: number | null;
  y_m: number | null;
  canopy_height_m: number;
  height_preset: string;
  height_source: 'entered' | 'preset' | 'default';
  height_is_estimate: boolean;
  canopy_width_m: number | null;
  window_id: number | null;
  spot_distance: string | null;
  spot_side: string | null;
  effective_from: string;
}
export interface Thresholds {
  survival: number;
  good_growth: number;
}
export interface LightVerdictOut {
  state: 'ready' | 'species_unknown' | 'not_available';
  reason: UnavailableReason | null;
  band: LightBand | null;
  scorch: boolean | null;
  basis_dli: number | null;
  light_class: LightClass | null;
  sun_tolerance: string | null;
  thresholds: Thresholds | null;
  thresholds_are_estimate: boolean;
  height_is_estimate: boolean;
}
export interface StandingRisk {
  risk_id: number;
  kind: string;
  explanation: string;
  fix: string;
  is_estimate: boolean;
}
export interface SpotPlace {
  room_id: number;
  words: string;
  band: LightBand | null;
  growing_season_dli: number;
  scorch: boolean;
}
export interface BestSpotAdvice {
  outcome: string;
  text: string;
  current_band: LightBand | null;
  current_dli: number | null;
  spots: { place: SpotPlace; step: { text: string } | null }[];
  scorch_warning: string | null;
  unavailable_reason: UnavailableReason | null;
  is_estimate: boolean;
}
export interface CareEntryOut {
  record: RecordRef;
  kind: CareKind;
  happened_at: string;
  approximate: boolean;
  origin: string;
  member: MemberRef;
  recorded_by: MemberRef;
  occurrence_id: number | null;
  amount_ml: number | null;
  strength: string | null;
  check_result: string | null;
}
export interface ReadingOut {
  record: RecordRef;
  check_kind: string;
  level: string;
  meaning: ReadingMeaning;
  happened_at: string;
  member: MemberRef;
  recorded_by: MemberRef;
}
export interface DecisionOut {
  decision: { local_date: string; made_at: string; action: string; reason: string; question: string | null };
  is_current: boolean;
}
export interface CheckAnswer {
  level: string;
  meaning: ReadingMeaning;
  label: string;
  not_yet_label: string | null;
}
export interface CheckWording {
  check_kind: string;
  short: string;
  question: string;
  answers: CheckAnswer[];
  method_hint: string;
  note: string | null;
}
export interface PlantDetailOut {
  facts: PlantFactsOut;
  placement: PlacementOut | null;
  light: LightVerdictOut;
  standing_risks: StandingRisk[];
  best_spot: BestSpotAdvice;
  advice: AdviceOut | null; // null for an archived plant
  items: OccurrenceItem[];
  recent_care: CareEntryOut[];
  recent_readings: ReadingOut[];
  decision: DecisionOut | null;
  check: CheckWording | null;
  quick_care: CareKind[];
  alerts: AlertOut[];
}

// -- monthly light (10.13)
export interface MonthLightOut {
  month: number;
  dli_level: number;
  dli_tilted: number;
  sun_hours: number;
}
export interface MonthlyLightOut {
  state: 'ready' | 'not_available';
  reason: UnavailableReason | null;
  current_month: number;
  months: MonthLightOut[];
  light_class: LightClass | null;
  thresholds: Thresholds | null;
  thresholds_are_estimate: boolean;
  height_is_estimate: boolean;
}

// -- heatmap (10.14)
export interface LegendBin {
  index: number;
  min_dli: number;
  max_dli: number | null;
  label: string;
  reaches: LightClass | null;
}
export type SpotKind = 'sill' | 'wall_band' | 'plant';
export interface HeatmapSpotOut {
  spot_id: string;
  kind: SpotKind;
  x_m: number;
  y_m: number;
  height_m: number;
  window_id: number | null;
  plant_id: number | null;
  dli_level: number[];
  sun_hours: number[];
  bins: number[];
  suitable: boolean | null;
}
export interface HeatmapOut {
  state: 'ready';
  stale: boolean;
  room_id: number;
  computed_at: string;
  heights_m: number[];
  spots: HeatmapSpotOut[];
  legend: LegendBin[];
  selected_plant_id: number | null;
  selection: 'none' | 'ready' | 'species_unknown';
  selected_plant_position: { x_m: number; y_m: number; height_m: number } | null;
}
export interface HeatmapPendingOut {
  state: 'preparing' | 'not_available';
  reason: UnavailableReason | null;
}
export interface PlantListItem {
  plant: PlantRef;
  species_name: string | null;
  room_id: number | null;
  room_name: string | null;
  outdoor: boolean;
}
export interface PlantsOut {
  plants: PlantListItem[];
}

// -- timeline (10.15)
export interface TimelinePhoto {
  type: 'photo';
  happened_at: string;
  attachment_id: number;
  source: string;
  view_type: string;
  uploader: MemberRef;
}
export interface TimelineStatus {
  type: 'status';
  happened_at: string;
  old_status: PlantStatus | null;
  new_status: PlantStatus;
  source: string | null;
  reason: string | null;
  member: MemberRef | null;
}
export interface TimelineCare {
  type: 'care';
  happened_at: string;
  entry: CareEntryOut;
}
export interface TimelineOut {
  plant_id: number;
  items: (TimelinePhoto | TimelineStatus | TimelineCare)[];
  truncated: boolean;
}

// -- writes (10.16-10.23)
export interface CompleteIn {
  seen_care_revision: number;
  response: TaskResponse;
  check_kind: string | null;
  level: string | null;
  observation: string | null;
  operation_id: string;
  override_stale: boolean;
}
export interface CompleteOut {
  outcome: 'completed' | 'already_resolved' | 'advice_changed';
  occurrence_id: number;
  record: RecordRef | null;
  hint: 'send_photo_in_chat' | null;
  resolved_by: MemberRef | null;
  resolved_at: string | null;
  can_water_too: boolean;
  advice: AdviceOut | null;
  evidence: Evidence[];
  can_override: boolean;
  state: PlantStateOut;
}
export interface CareOut {
  record: RecordRef;
  resolved_occurrence_ids: number[];
  state: PlantStateOut;
}
export interface ReadingOutcomeOut {
  record: RecordRef;
  meaning: ReadingMeaning;
  opened_watering_id: number | null;
  released_claim_ids: number[];
  state: PlantStateOut;
}
export interface GrowthOut {
  record: RecordRef;
}
export interface UndoOut {
  result: 'undone' | 'already_undone';
  state: PlantStateOut | null;
}
