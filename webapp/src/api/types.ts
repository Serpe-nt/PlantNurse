// JSON shapes of docs/contracts/web-api.md; every key is always present, absent values are null.
export interface MemberRef {
  member_id: number;
  display_name: string;
}

export interface MeOut {
  member: MemberRef;
  role: 'admin' | 'helper';
  is_admin: boolean;
  time_zone: string;
  language?: 'en' | 'uk'; // the member's language (i18n.md section 1.5); absent reads as English
  today: string; // YYYY-MM-DD, household-local
}

export interface StatusCounts {
  total: number;
  healthy: number;
  stressed: number;
  critical: number;
}

export interface HouseholdOut {
  plants: StatusCounts;
  rooms: number;
  due_today: number;
  must_do_today: number;
  attention: number;
  next_care_day: string | null;
  next_care_day_plant_count: number;
  missing_facts: number;
  location_set: boolean;
  report_unseen: boolean;
}

export interface AttributionsOut {
  weather: string;
  climate: string;
}
