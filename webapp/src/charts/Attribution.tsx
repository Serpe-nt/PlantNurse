import type { JSX } from 'preact';

/** The acknowledgement the sun chart and the light map must carry (brief item 13). */
export const COPERNICUS = 'Generated using Copernicus Climate Change Service information';

export function Attribution(): JSX.Element {
  return <p class="hint attribution">{COPERNICUS}</p>;
}
