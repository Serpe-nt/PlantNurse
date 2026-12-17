import type { JSX } from 'preact';
import { monthName } from '../care/time';
import type { Thresholds } from '../care/types';
import { t } from '../i18n';
import { axisNum, bars, LAYOUT, num, thresholdLines, yOf } from './scale';
import './charts.css';

interface Props {
  title: string;
  unit: string;
  values: { month: number; value: number }[];
  max: number;
  thresholds?: Thresholds | null;
  currentMonth: number;
  selected: number;
  onSelect: (month: number) => void;
}

/** Twelve bars, optionally against the survival and good-growth lines. Text carries every meaning. */
export function SunChart({ title, unit, values, max, thresholds = null, currentMonth, selected, onSelect }: Props): JSX.Element {
  const l = LAYOUT;
  const base = yOf(0, max, l);
  const lines = thresholds ? thresholdLines(thresholds, max, l) : [];
  return (
    <figure class="chart">
      <figcaption class="chart-title">
        {title} <span class="hint">({unit})</span>
      </figcaption>
      <svg viewBox={`0 0 ${l.width} ${l.height}`} class="chart-svg" role="img" aria-label={t('chart.aria', { title, unit })}>
        <line x1={l.left} x2={l.width - l.right} y1={base} y2={base} class="axis" />
        <text x={l.left - 4} y={base} class="axis-text" text-anchor="end" dominant-baseline="middle">0</text>
        <text x={l.left - 4} y={yOf(max, max, l)} class="axis-text" text-anchor="end" dominant-baseline="middle">{axisNum(max)}</text>
        {bars(values, max, l).map((bar) => {
          const value = values.find((v) => v.month === bar.month)?.value ?? 0;
          return (
            <g key={bar.month}>
              <rect
                x={bar.x}
                y={bar.y}
                width={bar.width}
                height={Math.max(bar.height, 0)}
                class={'bar' + (bar.month === selected ? ' bar-selected' : '') + (bar.month === currentMonth ? ' bar-current' : '')}
              />
              <rect
                x={bar.columnX}
                y={l.top}
                width={bar.columnWidth}
                height={base - l.top}
                class="hit"
                role="button"
                tabIndex={-1}
                aria-label={`${monthName(bar.month, 'long')}: ${num(value)} ${unit}`}
                onClick={() => onSelect(bar.month)}
              />
              <text x={bar.columnX + bar.columnWidth / 2} y={l.height - 18} class="axis-text" text-anchor="middle">
                {monthName(bar.month).slice(0, 1)}
              </text>
            </g>
          );
        })}
        {lines.map((line) => (
          <g key={line.key}>
            <line x1={l.left} x2={l.width - l.right} y1={line.y} y2={line.y} class={'threshold threshold-' + line.key} />
            <text
              x={l.left + 4}
              y={line.key === 'good_growth' ? line.y - 4 : line.y + 11}
              class="threshold-text"
            >
              {line.label}
            </text>
          </g>
        ))}
        <text
          x={l.left + ((currentMonth - 0.5) * (l.width - l.left - l.right)) / 12}
          y={l.height - 4}
          class="now-text"
          text-anchor="middle"
        >
          {t('chart.now')}
        </text>
      </svg>
    </figure>
  );
}
