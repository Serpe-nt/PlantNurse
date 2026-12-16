import type { JSX } from 'preact';
import { useRef } from 'preact/hooks';
import { compassText, dialAzimuth } from '../geometry/frame';
import { t, type Key } from '../i18n';

interface Props {
  rotation: number;
  onChange: (rotation: number) => void;
}

const SIZE = 132;

/** A compass dial: north is up; the arrow is the way the room's +y axis (wall A's outward side) points. */
export function CompassDial({ rotation, onChange }: Props): JSX.Element {
  const svg = useRef<SVGSVGElement>(null);
  const set = (event: PointerEvent): void => {
    const box = svg.current?.getBoundingClientRect();
    if (!box) return;
    const dx = event.clientX - (box.left + box.width / 2);
    const dy = event.clientY - (box.top + box.height / 2);
    if (dx !== 0 || dy !== 0) onChange(Math.round(dialAzimuth(dx, dy)) % 360);
  };
  const half = SIZE / 2;
  return (
    <svg
      ref={svg}
      class="dial"
      width={SIZE}
      height={SIZE}
      viewBox={`0 0 ${SIZE} ${SIZE}`}
      role="img"
      aria-label={t('ed.wallAFaces', { compass: compassText(rotation) })}
      onPointerDown={(event) => {
        svg.current?.setPointerCapture?.(event.pointerId);
        set(event);
      }}
      onPointerMove={(event) => event.buttons > 0 && set(event)}
    >
      <circle cx={half} cy={half} r={half - 4} class="dial-ring" />
      {[
        ['n', half, 16],
        ['e', SIZE - 12, half + 4],
        ['s', half, SIZE - 8],
        ['w', 12, half + 4],
      ].map(([point, x, y]) => (
        <text key={point} x={x} y={y} text-anchor="middle" class="dial-label">
          {t(`compass.${point}` as Key)}
        </text>
      ))}
      <g transform={`rotate(${rotation} ${half} ${half})`}>
        <line x1={half} y1={half} x2={half} y2={26} class="dial-arrow" />
        <polygon points={`${half},22 ${half - 6},34 ${half + 6},34`} class="dial-head" />
      </g>
      <circle cx={half} cy={half} r="4" class="dial-hub" />
    </svg>
  );
}
