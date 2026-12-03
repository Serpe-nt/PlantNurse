// Wording of the presets the editor offers. The numbers shown here are docs/contracts/domain.md section 5;
// the server holds the same table and is the one that uses it.
import type { GlazingPreset, HeightPreset, ObstructionPreset, Railing, WallReflectance } from './types';

export interface Option<T extends string> {
  value: T;
  label: string;
  hint?: string;
}

export const REFLECTANCE: Option<WallReflectance>[] = [
  { value: 'light', label: 'Light', hint: '0.6' },
  { value: 'medium', label: 'Medium', hint: '0.4' },
  { value: 'dark', label: 'Dark', hint: '0.2' },
];

export const GLAZING: Option<GlazingPreset>[] = [
  { value: 'single', label: 'Single', hint: '0.88' },
  { value: 'double', label: 'Double', hint: '0.78' },
  { value: 'low_e_double', label: 'Low-e double', hint: '0.70' },
  { value: 'triple', label: 'Triple', hint: '0.62' },
];

export const OBSTRUCTION: Option<ObstructionPreset>[] = [
  { value: 'open_sky', label: 'Open sky' },
  { value: 'partly_blocked', label: 'Partly blocked' },
  { value: 'heavily_blocked', label: 'Heavily blocked' },
];

export const HEIGHTS: Option<HeightPreset>[] = [
  { value: 'floor', label: 'Floor' },
  { value: 'sill', label: 'Sill' },
  { value: 'table', label: 'Table' },
  { value: 'shelf', label: 'Shelf' },
  { value: 'exact', label: 'Exact' },
];

// The railing's transmittance is never shown: the form names the type only.
export const RAILINGS: Option<Railing>[] = [
  { value: 'none', label: 'None' },
  { value: 'solid', label: 'Solid' },
  { value: 'glass', label: 'Glass' },
  { value: 'open', label: 'Open' },
];

export const YES_NO: Option<'yes' | 'no'>[] = [
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
];
