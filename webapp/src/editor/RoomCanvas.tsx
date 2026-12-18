import type { JSX } from 'preact';
import { useEffect, useRef, useState } from 'preact/hooks';
import {
  inwardOnScreen,
  northArrowRotation,
  type Point,
  roomToScreen,
  runsAlongX,
  screenToRoom,
  wallLabel,
  wallLength,
  windowSpan,
  WALLS,
  type Wall,
} from '../geometry/frame';
import { t } from '../i18n';
import type { PlantDraft, RoomDraft, WindowDraft } from './model';
import { dragPlant, dragWindow } from './snap';
import { IDENTITY, pan, pinch, toDrawing, zoomAt, type Pointer, type View } from './viewport';

export type Selection = { kind: 'window' | 'plant'; key: string } | null;

interface Props {
  room: RoomDraft;
  editable: boolean;
  selection: Selection;
  onSelect: (selection: Selection) => void;
  /** A drag in progress: the room as it would be. Not yet an undo step. */
  onDrag: (room: RoomDraft) => void;
  /** The pointer was lifted after a drag: make the last onDrag an undo step. */
  onDragEnd: () => void;
  view: View;
  onView: (view: View) => void;
}

const PAD = 52; // room to the walls' labels, in canvas pixels at zoom 1
const TAP_SLOP = 6; // pointer travel under which a press is a tap, not a drag
const HIT_PX = 44; // minimum touch target, in screen pixels

type Gesture =
  | { kind: 'pan'; start: View; from: Pointer; moved: boolean }
  | { kind: 'pinch'; start: View; from: readonly [Pointer, Pointer] }
  | { kind: 'window'; key: string; grab: number; from: Pointer; moved: boolean; base: RoomDraft }
  | { kind: 'plant'; key: string; grab: Point; from: Pointer; moved: boolean; base: RoomDraft };

const plantKey = (p: PlantDraft): string => String(p.plant_id);

export function RoomCanvas({ room, editable, selection, onSelect, onDrag, onDragEnd, view, onView }: Props): JSX.Element {
  const svg = useRef<SVGSVGElement>(null);
  const [size, setSize] = useState({ width: 360, height: 360 });
  const pointers = useRef(new Map<number, Pointer>());
  const gesture = useRef<Gesture | null>(null);

  // Not editable any more (a save began): a drag in progress ends without a change, so no stale base is committed.
  useEffect(() => {
    const g = gesture.current;
    if (!editable && g && (g.kind === 'window' || g.kind === 'plant')) gesture.current = null;
  }, [editable]);

  useEffect(() => {
    const element = svg.current;
    if (!element || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(() => {
      const width = Math.round(element.getBoundingClientRect().width);
      if (width > 0) setSize({ width, height: Math.min(520, Math.max(300, width)) });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const scale = Math.min((size.width - 2 * PAD) / room.width_m, (size.height - 2 * PAD) / room.depth_m);
  const originX = (size.width - (room.width_m * scale + 2 * PAD)) / 2; // centre the room sideways
  const z = view.zoom;
  const at = (x: number, y: number): Point => {
    const [px, py] = roomToScreen(room, x, y, scale, PAD);
    return [px + originX, py];
  };

  /** A pointer in canvas pixels, then in the drawing, then in room metres (through frame.ts). */
  const roomPoint = (p: Pointer, current: View = view): Point => {
    const d = toDrawing(current, p);
    return screenToRoom(room, d.x - originX, d.y, scale, PAD);
  };
  const canvasPoint = (event: PointerEvent): Pointer => {
    const box = svg.current?.getBoundingClientRect();
    return { x: event.clientX - (box?.left ?? 0), y: event.clientY - (box?.top ?? 0) };
  };
  const along = (wall: Wall, p: Pointer): number => {
    const [x, y] = roomPoint(p);
    return runsAlongX(wall) ? x : y;
  };

  const onPointerDown = (event: PointerEvent): void => {
    const p = canvasPoint(event);
    svg.current?.setPointerCapture?.(event.pointerId);
    pointers.current.set(event.pointerId, p);
    if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()] as [Pointer, Pointer];
      gesture.current = { kind: 'pinch', start: view, from: [a, b] };
      return;
    }
    const hit = (event.target as Element | null)?.closest<SVGElement>('[data-hit]');
    const kind = hit?.dataset.hit;
    const key = hit?.dataset.key;
    if (editable && kind === 'window' && key) {
      const win = room.windows.find((w) => w.key === key);
      if (win) {
        gesture.current = { kind: 'window', key, grab: along(win.wall, p) - win.offset_m, from: p, moved: false, base: room };
        return;
      }
    }
    if (editable && kind === 'plant' && key) {
      const plant = room.plants.find((q) => plantKey(q) === key);
      if (plant && plant.x_m !== null && plant.y_m !== null) {
        const [x, y] = roomPoint(p);
        gesture.current = { kind: 'plant', key, grab: [x - plant.x_m, y - plant.y_m], from: p, moved: false, base: room };
        return;
      }
    }
    gesture.current = { kind: 'pan', start: view, from: p, moved: false };
  };

  const onPointerMove = (event: PointerEvent): void => {
    const g = gesture.current;
    if (!g || !pointers.current.has(event.pointerId)) return;
    const p = canvasPoint(event);
    pointers.current.set(event.pointerId, p);
    if (g.kind === 'pinch') {
      const [a, b] = [...pointers.current.values()];
      if (a && b) onView(pinch(g.start, g.from, [a, b]));
      return;
    }
    const travelled = Math.hypot(p.x - g.from.x, p.y - g.from.y);
    if (!g.moved && travelled < TAP_SLOP) return;
    g.moved = true;
    if (g.kind === 'pan') {
      onView(pan(g.start, g.from, p));
    } else if (g.kind === 'window') {
      const win = g.base.windows.find((w) => w.key === g.key);
      if (!win) return;
      const others = g.base.windows.filter((w) => w.wall === win.wall && w.key !== win.key);
      const offset = dragWindow(room, win.wall, win, others, along(win.wall, p), g.grab);
      onDrag({ ...g.base, windows: g.base.windows.map((w) => (w.key === g.key ? { ...w, offset_m: offset } : w)) });
    } else {
      const [x, y] = roomPoint(p);
      const [px, py] = dragPlant(room, x - g.grab[0], y - g.grab[1]);
      onDrag({ ...g.base, plants: g.base.plants.map((q) => (plantKey(q) === g.key ? { ...q, x_m: px, y_m: py } : q)) });
    }
  };

  const onPointerUp = (event: PointerEvent): void => {
    pointers.current.delete(event.pointerId);
    const g = gesture.current;
    if (pointers.current.size > 0 && g?.kind === 'pinch') {
      // One finger stays down after a pinch: carry on as a pan from where it is.
      const [rest] = [...pointers.current.values()] as [Pointer];
      gesture.current = { kind: 'pan', start: view, from: rest, moved: true };
      return;
    }
    gesture.current = null;
    if (!g || event.type === 'pointercancel') {
      if (g && (g.kind === 'window' || g.kind === 'plant') && g.moved) onDragEnd();
      return;
    }
    if (g.kind === 'window' || g.kind === 'plant') {
      if (g.moved) onDragEnd();
      else onSelect({ kind: g.kind, key: g.key });
    } else if (g.kind === 'pan' && !g.moved) {
      onSelect(null);
    }
  };

  const [floorX, floorTop] = at(0, room.depth_m);
  const floorWidth = room.width_m * scale;
  const floorHeight = room.depth_m * scale;
  const px = (n: number): number => n / z; // a size that stays n screen pixels at any zoom

  const zoomBy = (factor: number): void => onView(zoomAt(view, { x: size.width / 2, y: size.height / 2 }, z * factor));

  return (
    <div class="canvas-wrap">
    <svg
      ref={svg}
      class="canvas"
      width="100%"
      height={size.height}
      viewBox={`0 0 ${size.width} ${size.height}`}
      role="group"
      aria-label={t('ed.planAria')}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
    >
      <g transform={`translate(${view.x} ${view.y}) scale(${z})`}>
        <rect x={floorX} y={floorTop} width={floorWidth} height={floorHeight} class="floor" />
        {WALLS.map((wall) => {
          const label = wallLabel(room.rotation_deg, wall);
          const [cx, cy] = at(
            wall === 'B' ? room.width_m : wall === 'D' ? 0 : room.width_m / 2,
            wall === 'A' ? room.depth_m : wall === 'C' ? 0 : room.depth_m / 2,
          );
          const gap = px(10);
          const [lx, ly] = [wall === 'B' ? cx + gap : wall === 'D' ? cx - gap : cx, wall === 'A' ? cy - gap : wall === 'C' ? cy + px(18) : cy];
          const turn = wall === 'B' ? 90 : wall === 'D' ? -90 : 0;
          return (
            <g key={wall}>
              <line {...line(at, wall, room)} class="wall" />
              <text x={lx} y={ly} font-size={px(11)} text-anchor="middle" class="wall-label" transform={`rotate(${turn} ${lx} ${ly})`}>
                {label}
              </text>
            </g>
          );
        })}
        {room.windows.map((w) => (
          <WindowShape key={w.key} win={w} room={room} at={at} z={z} selected={selection?.kind === 'window' && selection.key === w.key} editable={editable} />
        ))}
        {room.plants.map((p) =>
          p.x_m === null || p.y_m === null ? null : (
            <PlantShape key={plantKey(p)} plant={p} editable={editable} at={at} scale={scale} z={z} selected={selection?.kind === 'plant' && selection.key === plantKey(p)} />
          ),
        )}
      </g>
      <Rose rotation={room.rotation_deg} x={size.width - 34} y={34} />
    </svg>
    <div class="zoom-controls">
      <button type="button" class="icon-button" aria-label={t('ed.zoomIn')} onClick={() => zoomBy(1.4)}>
        +
      </button>
      <button type="button" class="icon-button" aria-label={t('ed.zoomOut')} onClick={() => zoomBy(1 / 1.4)}>
        −
      </button>
      <button type="button" class="icon-button" aria-label={t('ed.fit')} onClick={() => onView(IDENTITY)}>
        ⤢
      </button>
    </div>
    </div>
  );
}

/** The two ends of a wall, as the attributes of an SVG line. */
function line(at: (x: number, y: number) => Point, wall: Wall, room: RoomDraft): Record<string, number> {
  const length = wallLength(room, wall);
  const [a, b] = runsAlongX(wall)
    ? [at(0, wall === 'A' ? room.depth_m : 0), at(length, wall === 'A' ? room.depth_m : 0)]
    : [at(wall === 'B' ? room.width_m : 0, 0), at(wall === 'B' ? room.width_m : 0, length)];
  return { x1: a[0], y1: a[1], x2: b[0], y2: b[1] };
}

interface WindowShapeProps {
  win: WindowDraft;
  room: RoomDraft;
  at: (x: number, y: number) => Point;
  z: number;
  selected: boolean;
  editable: boolean;
}

function WindowShape({ win, room, at, z, selected, editable }: WindowShapeProps): JSX.Element {
  const span = windowSpan(room, win);
  const [x1, y1] = at(...span.start);
  const [x2, y2] = at(...span.end);
  const [x3, y3] = at(...span.outerEnd);
  const [x4, y4] = at(...span.outerStart);
  // The label sits inside the room, just off the window, so it never lands on the wall's own label.
  const [dx, dy] = inwardOnScreen(win.wall);
  const gap = 8 / z;
  const cx = (x1 + x2) / 2 + dx * gap;
  const cy = (y1 + y2) / 2 + dy * gap;
  const anchor = win.wall === 'B' ? 'end' : win.wall === 'D' ? 'start' : 'middle';
  const label = wallLabel(room.rotation_deg, win.wall);
  return (
    <g class={selected ? 'window selected' : 'window'}>
      <polygon points={`${x1},${y1} ${x2},${y2} ${x3},${y3} ${x4},${y4}`} class="reveal" />
      <line x1={x1} y1={y1} x2={x2} y2={y2} class="glass" stroke-width={5 / z} />
      <text x={cx} y={cy} font-size={9 / z} text-anchor={anchor} dominant-baseline="middle" class="window-label">
        {label}
      </text>
      {editable && <line x1={x1} y1={y1} x2={x2} y2={y2} class="hit" stroke-width={44 / z} data-hit="window" data-key={win.key} />}
    </g>
  );
}

interface PlantShapeProps {
  plant: PlantDraft;
  editable: boolean;
  at: (x: number, y: number) => Point;
  scale: number;
  z: number;
  selected: boolean;
}

/** At most 12 characters, cut on code points so an emoji is never split. */
export function shortLabel(nickname: string): string {
  const chars = Array.from(nickname);
  return chars.length > 12 ? chars.slice(0, 11).join('') + '…' : nickname;
}

function PlantShape({ plant, editable, at, scale, z, selected }: PlantShapeProps): JSX.Element | null {
  if (plant.x_m === null || plant.y_m === null) return null;
  const [cx, cy] = at(plant.x_m, plant.y_m);
  const radius = Math.max(((plant.canopy_width_m ?? 0.3) / 2) * scale, 7 / z);
  return (
    <g class={selected ? 'plant selected' : 'plant'}>
      <circle cx={cx} cy={cy} r={radius} class={plant.width_is_estimate ? 'canopy estimate' : 'canopy'} />
      <text x={cx} y={cy + radius + 11 / z} font-size={10 / z} text-anchor="middle" class="plant-label">
        {shortLabel(plant.nickname)}
      </text>
      {editable && <circle cx={cx} cy={cy} r={HIT_PX / 2 / z} class="hit" data-hit="plant" data-key={String(plant.plant_id)} />}
    </g>
  );
}

/** The compass rose: north is drawn r degrees counter-clockwise from up. Fixed on screen, never zoomed. */
function Rose({ rotation, x, y }: { rotation: number; x: number; y: number }): JSX.Element {
  return (
    <g class="rose" transform={`translate(${x} ${y})`} role="img" aria-label={t('compass.north')}>
      <circle r="22" class="rose-ring" />
      <g transform={`rotate(${northArrowRotation(rotation)})`}>
        <polygon points="0,-18 5,2 -5,2" class="rose-north" />
        <text y="-23" font-size="10" text-anchor="middle" class="rose-label">
          {t('compass.n')}
        </text>
      </g>
    </g>
  );
}
