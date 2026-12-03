import type { JSX } from 'preact';
import type { Option } from './presets';

interface Props<T extends string> {
  label: string;
  value: T | null;
  options: readonly Option<T>[];
  onChange: (value: T) => void;
  disabled?: boolean;
}

/** One of a few labelled buttons (a radio group). Each button is at least 44 px tall. */
export function Choice<T extends string>({ label, value, options, onChange, disabled = false }: Props<T>): JSX.Element {
  return (
    <div class="choice" role="radiogroup" aria-label={label}>
      <span class="field-label">{label}</span>
      <div class="choice-buttons">
        {options.map((option) => (
          <button
            key={option.value}
            type="button"
            role="radio"
            aria-checked={option.value === value}
            class={option.value === value ? 'choice-button selected' : 'choice-button'}
            disabled={disabled}
            onClick={() => onChange(option.value)}
          >
            <span>{option.label}</span>
            {option.hint && <span class="choice-hint">{option.hint}</span>}
          </button>
        ))}
      </div>
    </div>
  );
}
