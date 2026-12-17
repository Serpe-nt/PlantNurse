import type { JSX } from 'preact';
import { useEffect, useState } from 'preact/hooks';
import { fmtNum, t } from '../i18n';

interface Props {
  label: string;
  value: number | null;
  onChange: (value: number | null) => void;
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
}

/** The number in `text` when it is a finite number, else null (an empty or half-typed field). */
export function parseNumber(text: string): number | null {
  const value = Number(text.trim().replace(',', '.').replace('−', '-'));
  return text.trim() === '' || !Number.isFinite(value) ? null : value;
}

export function NumberField({ label, value, onChange, min, max, step = 1, unit }: Props): JSX.Element {
  const [text, setText] = useState(value === null ? '' : fmtNum(value));
  useEffect(() => {
    if (parseNumber(text) !== value) setText(value === null ? '' : fmtNum(value));
  }, [value]);
  const set = (next: string): void => {
    setText(next);
    onChange(parseNumber(next));
  };
  const nudge = (direction: 1 | -1): void => {
    const base = value ?? 0;
    const next = Math.round((base + direction * step) / step) * step;
    const clamped = Math.min(max ?? Infinity, Math.max(min ?? -Infinity, next));
    set(fmtNum(Number(clamped.toFixed(6))));
  };
  return (
    <label class="field">
      <span class="field-label">{label}</span>
      <span class="field-control">
        <button type="button" class="icon-button" aria-label={t('ui.decrease', { label })} onClick={() => nudge(-1)}>
          −
        </button>
        <input
          class="field-input"
          type="text"
          inputMode="decimal"
          value={text}
          onInput={(event) => set(event.currentTarget.value)}
        />
        {unit && <span class="field-unit">{unit}</span>}
        <button type="button" class="icon-button" aria-label={t('ui.increase', { label })} onClick={() => nudge(1)}>
          +
        </button>
      </span>
    </label>
  );
}
