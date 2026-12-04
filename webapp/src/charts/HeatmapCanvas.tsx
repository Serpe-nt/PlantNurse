import type { JSX } from 'preact';
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import type { HeatmapSpotOut } from '../care/types';
import { fitScale, layoutMarkers, markerRadius, nearestMarker } from './heatmap';
import { drawScene, type DrawRoom } from './heatmapDraw';
import './charts.css';

const PAD = 22;
const DEFAULT_WIDTH = 328;

interface Props {
  room: DrawRoom;
  spots: HeatmapSpotOut[];
  month: number;
  selectedSpotId: string | null;
  current: { x_m: number; y_m: number } | null;
  label: string;
  onSelect: (spot: HeatmapSpotOut | null) => void;
}

const cssVar = (el: Element, name: string, fallback: string): string => getComputedStyle(el).getPropertyValue(name).trim() || fallback;

/** The room with its spots on a canvas. The page's own list repeats every spot in words. */
export function HeatmapCanvas({ room, spots, month, selectedSpotId, current, label, onSelect }: Props): JSX.Element {
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  const [theme, setTheme] = useState(0);

  useEffect(() => {
    const el = wrap.current;
    if (!el) return undefined;
    const measure = (): void => setWidth(Math.max(240, Math.floor(el.clientWidth) || DEFAULT_WIDTH));
    measure();
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    resize?.observe(el);
    // A theme change rewrites data-theme or the --tg-* variables on <html>: draw again.
    const mutate = new MutationObserver(() => setTheme((n) => n + 1));
    mutate.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme', 'style'] });
    return () => {
      resize?.disconnect();
      mutate.disconnect();
    };
  }, []);

  const scale = fitScale(room, width, Math.min(window.innerHeight * 0.6, 520), PAD);
  const height = Math.ceil(room.depth_m * scale + 2 * PAD);
  const markers = useMemo(() => layoutMarkers(room, spots, month, scale, PAD), [room, spots, month, scale]);

  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext('2d');
    if (!el || !ctx) return; // jsdom has no canvas: the list below still carries everything
    const ratio = window.devicePixelRatio || 1;
    el.width = Math.round(width * ratio);
    el.height = Math.round(height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    drawScene(
      ctx,
      {
        room, markers, scale, pad: PAD, radius: markerRadius(markers), selectedSpotId, current,
        colors: {
          text: cssVar(el, '--text', '#111111'), card: cssVar(el, '--card', '#ffffff'),
          hint: cssVar(el, '--hint', '#6b7075'), accent: cssVar(el, '--accent', '#2481cc'),
        },
      },
      width,
      height,
    );
  }, [room, markers, scale, width, height, selectedSpotId, current, theme]);

  const onPointerDown = (event: PointerEvent): void => {
    const box = (event.currentTarget as HTMLCanvasElement).getBoundingClientRect();
    onSelect(nearestMarker(markers, event.clientX - box.left, event.clientY - box.top)?.spot ?? null);
  };

  return (
    <div class="heat-wrap" ref={wrap}>
      <canvas
        ref={canvas}
        class="heat-canvas"
        role="img"
        aria-label={label}
        style={{ width: width + 'px', height: height + 'px' }}
        onPointerDown={onPointerDown}
      />
    </div>
  );
}
