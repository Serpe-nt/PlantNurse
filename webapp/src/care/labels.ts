import { labels, t } from '../i18n';
import type { CareKind, ReadingMeaning, TaskKind } from './types';

// Every map reads its catalog text when used, so it follows the member's language. An unknown code reads as undefined.
export const KIND_LABEL = labels<TaskKind>('kind') as Record<TaskKind, string>;

export const CARE_LABEL = labels<CareKind>('carelabel') as Partial<Record<CareKind, string>>;
/** Past tense of what a care entry recorded, for the history lists. */
export const CARE_PAST = labels<CareKind>('carepast') as Partial<Record<CareKind, string>>;
/** What was recorded, as a noun, for "Recorded: ..." lines. */
export const CARE_NOUN = labels<CareKind>('carenoun') as Partial<Record<CareKind, string>>;

export const MEANING_TEXT = labels<ReadingMeaning>('meaning');

/** A reservoir "fine" is a veto for refills, never "too wet" (care-rules.md section 1). */
export const meaningText = (meaning: ReadingMeaning, checkKind: string | null): string =>
  meaning === 'veto' && checkKind === 'reservoir' ? t('meaning.veto_reservoir') : MEANING_TEXT[meaning];

export const STATUS_LABEL = labels<'healthy' | 'stressed' | 'critical'>('status');

export const ALERT_LABEL = labels<'frost' | 'heat' | 'gust' | 'overdue_trouble' | 'pests_nearby'>('alert');

export const ATTENTION_LABEL = labels<'critical' | 'stressed' | 'overdue' | 'urgent_alert' | 'risk'>('attention');

export const ADVICE_ACTION = labels<'water' | 'check_first' | 'skip' | 'alert'>('action');

export const FEED_TEXT = labels<'full' | 'half' | 'held'>('feed');

export const ESTIMATE_FLAG_TEXT = labels<string>('flag') as Record<string, string | undefined>;

export const BAND_LABEL = labels<'too_dark' | 'low' | 'good' | 'very_bright'>('band');

export const UNAVAILABLE_TEXT = labels<string>('unavail') as Record<string, string | undefined>;

/** Code words (reading levels, pot, medium, drainage) in the member's language; an unknown code reads as its words. */
export const words = (prefix: 'level' | 'potsize' | 'potmaterial' | 'medium' | 'drainage', code: string): string =>
  (labels<string>(prefix) as Record<string, string | undefined>)[code] ?? code.replace(/_/g, ' ');

/** The unit of daily light: mol/m²/day in English, моль/м²/добу in Ukrainian. */
export const unitDli = (): string => t('unit.dli');
