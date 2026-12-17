import { afterEach, describe, expect, it } from 'vitest';
import { en } from './en';
import { fmtNum, getLanguage, hasKey, labelledEstimate, labels, locale, lookup, pluralCategory, setLanguage, t, tn, type Key } from './index';
import type { Entry } from './types';
import { uk } from './uk';

afterEach(() => setLanguage('en'));

describe('regression: Ukrainian sentence ends', () => {
  it('drops a sentence dot right after a value that ends in a dot, in Ukrainian only', () => {
    setLanguage('uk');
    expect(t('care.snoozedTo', { day: 'пт, 18 груд.' })).toBe('Відкладено до пт, 18 груд.');
    expect(t('care.snoozedTo', { day: 'пт, 18' })).toBe('Відкладено до пт, 18.');
    setLanguage('en');
    expect(t('care.snoozedTo', { day: 'Fri 18 Dec.' })).toBe('Snoozed to Fri 18 Dec..');
  });

  it('uses the nominative plural for 2 to 4 missing facts and the genitive from 5', () => {
    setLanguage('uk');
    expect(tn('home.missingFacts', 2)).toBe('Для 2 рослин ще є факти, які можна додати.');
    expect(tn('home.missingFacts', 5)).toBe('Для 5 рослин ще є факти, які можна додати.');
  });
});

const CATALOGS: Record<'en' | 'uk', Record<string, Entry>> = { en, uk };
const FORMS = { en: ['one', 'other'], uk: ['one', 'few', 'many'] } as const;
const forms = (entry: Entry): string[] => (typeof entry === 'string' ? [entry] : Object.values(entry).filter((x): x is string => x !== undefined));
const placeholders = (text: string): string[] => [...new Set([...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1] as string))].sort();
const entryPlaceholders = (entry: Entry): string[] => [...new Set(forms(entry).flatMap(placeholders))].sort();

describe('the catalogs', () => {
  it('have the same keys in English and Ukrainian', () => {
    expect(Object.keys(uk).sort()).toEqual(Object.keys(en).sort());
  });

  it('give every key the same placeholders in both languages and in every plural form', () => {
    for (const [key, entry] of Object.entries(en)) {
      const other = (uk as Record<string, Entry>)[key] as Entry;
      expect(entryPlaceholders(other), key).toEqual(entryPlaceholders(entry));
      for (const form of forms(entry)) expect(placeholders(form), key).toEqual(entryPlaceholders(entry));
      for (const form of forms(other)) expect(placeholders(form), key).toEqual(entryPlaceholders(entry));
    }
  });

  it('give a plural entry exactly the forms its language needs, and a plain entry a text', () => {
    for (const lang of ['en', 'uk'] as const) {
      for (const [key, entry] of Object.entries(CATALOGS[lang])) {
        if (typeof entry === 'string') {
          expect(entry.length, key).toBeGreaterThan(0);
        } else {
          expect(Object.keys(entry).sort(), `${lang} ${key}`).toEqual([...FORMS[lang]].sort());
        }
      }
    }
  });

  it('are not a copy of English: only a few texts are the same (OK, a two-part layout, axis letters)', () => {
    const same = Object.keys(en).filter((k) => JSON.stringify((en as Record<string, Entry>)[k]) === JSON.stringify((uk as Record<string, Entry>)[k]));
    expect(same.sort()).toEqual(['field.x_m', 'field.y_m', 'plant.histCare', 'ui.ok']);
  });

  it('are plural in both languages for the same keys', () => {
    for (const [key, entry] of Object.entries(en)) expect(typeof (uk as Record<string, Entry>)[key], key).toBe(typeof entry);
  });

  it('hold no word in Latin letters in Ukrainian, except units, wall and axis letters, and OK', () => {
    const stray: string[] = [];
    for (const [key, entry] of Object.entries(uk)) {
      for (const form of forms(entry)) {
        const bare = form.replace(/\{\w+\}/g, '').replace(/°C/g, '');
        for (const word of bare.match(/[A-Za-z]+/g) ?? []) {
          if (word.length > 1 && word !== 'OK') stray.push(`${key}: ${word}`);
        }
      }
    }
    expect(stray).toEqual([]);
  });

  it('write the Ukrainian apostrophe as ʼ (U+02BC), never ’ or \' between Cyrillic letters', () => {
    const bad: string[] = [];
    for (const [key, entry] of Object.entries(uk)) {
      for (const form of forms(entry)) if (/\p{Script=Cyrillic}[’']\p{Script=Cyrillic}/u.test(form)) bad.push(key);
    }
    expect(bad).toEqual([]);
  });

  it('name every code the screens look up by prefix', () => {
    const kinds = ['water', 'check', 'refill', 'reservoir_check', 'water_change', 'flush', 'rotate', 'clean_leaves', 'feed', 'mist', 'humidity_care', 'pest_check', 'repot_check', 'follow_up', 'rescue_checkpoint', 'pest_treatment', 'pest_inspection', 'isolate', 'set_traps', 'photo_request', 'intake_question', 'risk_fix', 'seasonal_advice'];
    for (const kind of kinds) expect(hasKey('kind.' + kind), kind).toBe(true);
    const past = ['water', 'feed', 'mist', 'rotate', 'clean_leaves', 'repot', 'pest_check', 'pest_treatment', 'refill', 'water_change', 'flush', 'humidity_care', 'isolate', 'set_traps'];
    for (const kind of past) expect(hasKey('carepast.' + kind), kind).toBe(true);
    const levels = ['dry', 'still_moist', 'moist', 'wet', 'dry_through', 'moist_below', 'light_silvery', 'heavy_or_green', 'empty', 'low', 'fine'];
    for (const level of levels) expect(hasKey('level.' + level), level).toBe(true);
    for (const m of ['soil', 'bark', 'clay_pebbles_reservoir', 'water_culture', 'unknown']) expect(hasKey('medium.' + m), m).toBe(true);
    for (const p of ['small', 'medium', 'large', 'extra_large', 'unknown']) expect(hasKey('potsize.' + p), p).toBe(true);
    for (const p of ['plastic', 'terracotta', 'glazed_ceramic', 'other', 'unknown']) expect(hasKey('potmaterial.' + p), p).toBe(true);
    for (const p of ['yes', 'no', 'unknown']) expect(hasKey('drainage.' + p), p).toBe(true);
  });
});

describe('plural categories', () => {
  const counts = [0, 1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 101, 111];
  it('are the CLDR ones for English', () => {
    expect(counts.map((n) => pluralCategory('en', n))).toEqual(['other', 'one', 'other', 'other', 'other', 'other', 'other', 'other', 'other', 'other', 'other', 'other', 'other']);
  });
  it('are the CLDR ones for Ukrainian', () => {
    expect(counts.map((n) => pluralCategory('uk', n))).toEqual(['many', 'one', 'few', 'few', 'many', 'many', 'many', 'many', 'one', 'few', 'many', 'one', 'many']);
  });
});

describe('t and tn', () => {
  it('fill {placeholders} and read the language of the moment', () => {
    expect(t('care.due', { day: 'Thu' })).toBe('Due Thu');
    setLanguage('uk');
    expect(getLanguage()).toBe('uk');
    expect(locale()).toBe('uk-UA');
    expect(t('care.due', { day: 'чт' })).toBe('Термін: чт');
  });

  it('pick the plural form with {count}', () => {
    expect([1, 2].map((n) => tn('plant.count', n))).toEqual(['1 plant', '2 plants']);
    setLanguage('uk');
    expect([1, 2, 5, 11, 21, 22, 25].map((n) => tn('plant.count', n))).toEqual(['1 рослина', '2 рослини', '5 рослин', '11 рослин', '21 рослина', '22 рослини', '25 рослин']);
  });

  it('refuse a plural as a plain text and the other way round', () => {
    expect(() => t('plant.count')).toThrow();
    expect(() => tn('ui.ok', 1)).toThrow();
  });

  it('treat anything but "uk" as English', () => {
    setLanguage('uk');
    setLanguage(undefined);
    expect(getLanguage()).toBe('en');
    setLanguage('de');
    expect(getLanguage()).toBe('en');
  });

  it('answer a code the catalog does not know with undefined, and map labels by prefix', () => {
    expect(lookup('kind.nope')).toBeUndefined();
    const kinds = labels<'water' | 'nope'>('kind');
    expect(kinds.water).toBe('Water');
    expect(kinds.nope).toBeUndefined();
    setLanguage('uk');
    expect(kinds.water).toBe('Полити');
  });

  it('write numbers with a decimal point or comma, no thousands separator, and mark estimates', () => {
    expect(fmtNum(2.5)).toBe('2.5');
    expect(fmtNum(12345.5)).toBe('12345.5');
    expect(fmtNum(6.3, 1)).toBe('6.3');
    expect(labelledEstimate('1.2 m')).toBe('1.2 m (estimate)');
    setLanguage('uk');
    expect(fmtNum(2.5)).toBe('2,5');
    expect(fmtNum(6, 1)).toBe('6,0');
    expect(labelledEstimate('1,2 м')).toBe('1,2 м (орієнтовно)');
  });

  it('keep every Key a plain text or a plural, checked by use', () => {
    const plural = Object.keys(en).filter((k) => typeof (en as Record<string, Entry>)[k] !== 'string');
    expect(plural.sort()).toEqual(['ed.windowsHeading', 'home.missingFacts', 'home.plantsLabel', 'plant.count', 'sun.directText']);
    const sample: Key = 'ui.ok';
    expect(t(sample)).toBe('OK');
  });
});
