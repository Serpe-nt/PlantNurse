import type { CareKind, ReadingMeaning, TaskKind } from './types';

export const KIND_LABEL: Record<TaskKind, string> = {
  water: 'Water',
  check: 'Check the soil',
  refill: 'Refill the reservoir',
  reservoir_check: 'Check the reservoir',
  water_change: 'Change the water',
  flush: 'Flush the soil',
  rotate: 'Rotate',
  clean_leaves: 'Clean the leaves',
  feed: 'Feed',
  mist: 'Mist',
  humidity_care: 'Humidity care',
  pest_check: 'Pest check',
  repot_check: 'Repot check',
  follow_up: 'Follow-up',
  rescue_checkpoint: 'Rescue checkpoint',
  pest_treatment: 'Pest treatment',
  pest_inspection: 'Pest inspection',
  isolate: 'Isolate',
  set_traps: 'Set traps',
  photo_request: 'Photo request',
  intake_question: 'Question',
  risk_fix: 'Fix a risk',
  seasonal_advice: 'Seasonal advice',
};

export const CARE_LABEL: Partial<Record<CareKind, string>> = {
  water: 'Water',
  feed: 'Feed',
  mist: 'Mist',
  rotate: 'Rotate',
  clean_leaves: 'Clean leaves',
};
/** Past tense of what a care entry recorded, for the history lists. */
export const CARE_PAST: Partial<Record<CareKind, string>> = {
  water: 'Watered',
  feed: 'Fed',
  mist: 'Misted',
  rotate: 'Rotated',
  clean_leaves: 'Cleaned the leaves',
  repot: 'Repotted',
  pest_check: 'Checked for pests',
  pest_treatment: 'Treated for pests',
  refill: 'Refilled the reservoir',
  water_change: 'Changed the water',
  flush: 'Flushed the soil',
  humidity_care: 'Humidity care',
  isolate: 'Isolated',
  set_traps: 'Set traps',
};
/** What was recorded, as a noun, for "Recorded: ..." lines. */
export const CARE_NOUN: Partial<Record<CareKind, string>> = {
  water: 'watering',
  feed: 'feeding',
  mist: 'misting',
  rotate: 'rotation',
  clean_leaves: 'leaf cleaning',
};

export const MEANING_TEXT: Record<ReadingMeaning, string> = {
  ready: 'ready to water',
  not_ready: 'not ready yet',
  veto: 'too wet to water',
};

export const STATUS_LABEL = { healthy: 'Healthy', stressed: 'Stressed', critical: 'Critical' } as const;

export const ALERT_LABEL = {
  frost: 'Frost expected',
  heat: 'Heat expected',
  gust: 'Strong wind expected',
  overdue_trouble: 'Overdue care for a struggling plant',
  pests_nearby: 'Pests nearby',
} as const;

export const ATTENTION_LABEL = {
  critical: 'Critical',
  stressed: 'Stressed',
  overdue: 'Overdue care',
  urgent_alert: 'Urgent alert',
  risk: 'Open risk',
} as const;

export const ADVICE_ACTION = {
  water: 'Water it',
  check_first: 'Check the soil first',
  skip: 'Do not water yet',
  alert: 'Needs attention',
} as const;

export const FEED_TEXT = { full: 'Feed at full strength', half: 'Feed at half strength', held: 'Do not feed now' } as const;

export const ESTIMATE_FLAG_TEXT: Record<string, string> = {
  unreviewed_profile: 'the species profile has not been reviewed',
  generic_profile: 'the species profile is generic',
  unknown_species: 'the species is unknown',
  height_default: 'the plant height was not entered',
  no_cycle_yet: 'no watering cycle has been recorded yet',
  estimator_date: 'the next date is an estimate',
  light_unavailable: 'the light is not available',
};

export const BAND_LABEL = { too_dark: 'Too dark', low: 'Low', good: 'Good', very_bright: 'Very bright' } as const;

export const UNAVAILABLE_TEXT: Record<string, string> = {
  no_location: 'The household location is not set yet. Set it in the chat.',
  no_placement: 'Place the plant in a room first.',
  not_computed: 'The light has not been computed yet.',
  computing: 'The light is being computed.',
  service_unavailable: 'The light service is not available right now.',
  outdoor: 'This is for indoor plants.',
};

export const UNIT = 'mol/m²/day';
