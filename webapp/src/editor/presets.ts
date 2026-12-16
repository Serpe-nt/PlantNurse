// Wording of the presets the editor offers. The numbers shown here are docs/contracts/domain.md section 5;
// the server holds the same table and is the one that uses it.
import { lookup } from '../i18n';
import type { GlazingPreset, HeightPreset, ObstructionPreset, Railing, WallReflectance } from './types';

export interface Option<T extends string> {
  value: T;
  label: string;
  hint?: string;
}

// The lists are built when used, so the labels follow the member's language.
const options = <T extends string>(group: string, values: readonly T[], hints: Partial<Record<T, string>> = {}): Option<T>[] =>
  values.map((value) => {
    const hint = hints[value];
    return { value, label: lookup(`preset.${group}.${value}`) ?? value, ...(hint ? { hint } : {}) };
  });

export const reflectance = (): Option<WallReflectance>[] =>
  options('reflectance', ['light', 'medium', 'dark'], { light: '0.6', medium: '0.4', dark: '0.2' });

export const glazing = (): Option<GlazingPreset>[] =>
  options('glazing', ['single', 'double', 'low_e_double', 'triple'], { single: '0.88', double: '0.78', low_e_double: '0.70', triple: '0.62' });

export const obstruction = (): Option<ObstructionPreset>[] => options('obstruction', ['open_sky', 'partly_blocked', 'heavily_blocked']);

export const heights = (): Option<HeightPreset>[] => options('height', ['floor', 'sill', 'table', 'shelf', 'exact']);

// The railing's transmittance is never shown: the form names the type only.
export const railings = (): Option<Railing>[] => options('railing', ['none', 'solid', 'glass', 'open']);

export const yesNo = (): Option<'yes' | 'no'>[] => [
  { value: 'yes', label: lookup('ui.yes') ?? 'yes' },
  { value: 'no', label: lookup('ui.no') ?? 'no' },
];
