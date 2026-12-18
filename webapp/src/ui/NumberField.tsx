import type { JSX } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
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
  // True between an edit made here and the render it causes: the parent may store a different value
  // (a wrapped or clamped one), and that must not rewrite the text while the member is still typing.
  const typed = useRef(false);
  useEffect(() => {
    if (typed.current) return;
    if (parseNumber(text) !== value) setText(value === null ? '' : fmtNum(value));
  }, [value]);
  useEffect(() => {
    typed.current = false;
  });
  const show = (): string => (value === null ? '' : fmtNum(value));
  const set = (next: string): void => {
    typed.current = true;
    setText(next);
    onChange(parseNumber(next));
  };
  const nudge = (direction: 1 | -1): void => {
    // One step from where the value is, not a jump to the next grid line.
    const next = Number(((value ?? 0) + direction * step).toFixed(6));
    const clamped = Math.min(max ?? Infinity, Math.max(min ?? -Infinity, next));
    set(fmtNum(Number(clamped.toFixed(6))));
  };
  // The buttons sit beside the label, not inside it, so the input is named by the label and unit only.
  return (
    <div class="field-split">
      <button type="button" class="icon-button field-minus" aria-label={t('ui.decrease', { label })} onClick={() => nudge(-1)}>
        −
      </button>
      <label class="field field-number">
        <span class="field-label">{label}</span>
        <span class="field-control">
          <input
            class="field-input"
            type="text"
            inputMode="decimal"
            value={text}
            onInput={(event) => set(event.currentTarget.value)}
            onBlur={() => setText(show())}
          />
          {unit && <span class="field-unit">{unit}</span>}
        </span>
      </label>
      <button type="button" class="icon-button field-plus" aria-label={t('ui.increase', { label })} onClick={() => nudge(1)}>
        +
      </button>
    </div>
  );
}
