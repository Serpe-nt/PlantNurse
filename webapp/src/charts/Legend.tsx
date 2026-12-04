import type { JSX } from 'preact';
import type { LegendBin } from '../care/types';
import { binFill, textOn } from './heatmap';
import './charts.css';

/** One row per bin: swatch (colour and hatching), its number, and the server's own words for it. */
export function Legend({ legend }: { legend: LegendBin[] }): JSX.Element {
  return (
    <ol class="legend" aria-label="Legend">
      {legend.map((bin) => (
        <li key={bin.index}>
          <span class={'swatch swatch-' + bin.index} style={{ background: binFill(bin.index), color: textOn(binFill(bin.index)) }} aria-hidden="true">
            {bin.index}
          </span>
          <span>{bin.label}</span>
        </li>
      ))}
    </ol>
  );
}

/** The marker shapes, in words. */
export function ShapeKey(): JSX.Element {
  return (
    <p class="hint">
      Square: on the sill. Circle: along the wall. Diamond: where a plant stands. Ring: suits the plant you picked. Cross: its
      current spot.
    </p>
  );
}
