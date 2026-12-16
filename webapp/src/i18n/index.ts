import { useEffect, useState } from 'preact/hooks';
import { en } from './en';
import type { Entry, PluralForms } from './types';
import { uk } from './uk';

export type Lang = 'en' | 'uk';
export type Key = keyof typeof en;
export type Params = Record<string, string | number>;

const CATALOGS: Record<Lang, Record<string, Entry>> = { en, uk };
const LOCALES: Record<Lang, string> = { en: 'en-GB', uk: 'uk-UA' };

let current: Lang = 'en';
const listeners = new Set<() => void>();

export const getLanguage = (): Lang => current;
/** The BCP 47 tag Intl gets: en-GB or uk-UA (i18n.md section 6.3). */
export const locale = (): string => LOCALES[current];
/**
 * The locale of the day and date formats that always followed the device in English (shortcut: kept so English
 * output does not change, rule 3.2; use locale() once the owner accepts en-GB there).
 */
export const dateLocale = (): string | undefined => (current === 'uk' ? LOCALES.uk : undefined);

/** The member's language from /api/me; anything but "uk" is English. Screens redraw when it changes. */
export function setLanguage(next: string | null | undefined): void {
  const lang: Lang = next === 'uk' ? 'uk' : 'en';
  if (lang === current) return;
  current = lang;
  if (typeof document !== 'undefined') document.documentElement.lang = lang;
  listeners.forEach((fn) => fn());
}

/** Re-render the caller when the language changes. */
export function useLanguage(): Lang {
  const [, tick] = useState(0);
  useEffect(() => {
    const fn = (): void => tick((n) => n + 1);
    listeners.add(fn);
    return () => void listeners.delete(fn);
  }, []);
  return current;
}

// Outside English a sentence dot right after a value that already ends in one ("пт, 18 груд.") is dropped (i18n.md 2.4).
const fill = (text: string, params?: Params): string =>
  params
    ? text.replace(/\{(\w+)\}(\.?)/g, (whole, name: string, dot: string) => {
        if (!(name in params)) return whole;
        const value = String(params[name]);
        return dot && current !== 'en' && value.endsWith('.') ? value : value + dot;
      })
    : text;

export const hasKey = (key: string): key is Key => key in CATALOGS[current];

/** A plain text of the catalog in the current language. */
export function t(key: Key, params?: Params): string {
  const entry = CATALOGS[current][key];
  if (typeof entry !== 'string') throw new Error('catalog key is not a plain text: ' + key);
  return fill(entry, params);
}

/** The text for a key built from a code (e.g. "kind." + kind), or undefined when the catalog has none. */
export function lookup(key: string, params?: Params): string | undefined {
  const entry = hasKey(key) ? CATALOGS[current][key] : undefined;
  return typeof entry === 'string' ? fill(entry, params) : undefined;
}

export function pluralCategory(lang: Lang, count: number): keyof PluralForms {
  return new Intl.PluralRules(LOCALES[lang]).select(count) as keyof PluralForms;
}

/** A plural entry for `count`; {count} is available in the text. */
export function tn(key: Key, count: number, params?: Params): string {
  const entry = CATALOGS[current][key];
  if (entry === undefined || typeof entry === 'string') throw new Error('catalog key is not a plural: ' + key);
  const form = entry[pluralCategory(current, count)] ?? entry.other ?? entry.many;
  return fill(form ?? '', { count: fmtNum(count), ...params });
}

/**
 * An object whose properties are the catalog texts under "prefix." (read when used, so the language of the
 * moment counts): LABELS.water is t("prefix.water"). A code the catalog does not know reads as undefined.
 */
export function labels<K extends string>(prefix: string): Record<K, string> {
  return new Proxy({} as Record<K, string>, {
    get: (_target, code) => (typeof code === 'string' ? lookup(prefix + '.' + code) : undefined),
    has: (_target, code) => typeof code === 'string' && hasKey(prefix + '.' + code),
  });
}

const formats = new Map<string, Intl.NumberFormat>();
function numberFormat(digits: number | null): Intl.NumberFormat {
  const id = locale() + ':' + digits;
  let format = formats.get(id);
  if (!format) {
    format = new Intl.NumberFormat(
      locale(),
      digits === null
        ? { maximumFractionDigits: 20, useGrouping: false }
        : { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false },
    );
    formats.set(id, format);
  }
  return format;
}

/** A number as people write it in the current language: decimal point or comma, no thousands separator. */
export const fmtNum = (value: number | null, digits: number | null = null): string =>
  value === null ? '–' : numberFormat(digits).format(value);

/** "<text> (estimate)" in the current language. */
export const labelledEstimate = (text: string): string => t('est.labelled', { text });
