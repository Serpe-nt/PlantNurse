import {
  roomToScreen, wallLabel, windowSpan, type RoomFrame, type Wall, type WindowFrame,
} from '../geometry/frame';
import { t } from '../i18n';
import { binFill, textOn, type Marker } from './heatmap';

export interface DrawRoom extends RoomFrame {
  windows: WindowFrame[];
}

export interface Colors {
  text: string;
  card: string;
  hint: string;
  accent: string;
}

export interface Scene {
  room: DrawRoom;
  markers: Marker[];
  scale: number;
  pad: number;
  radius: number;
  colors: Colors;
  selectedSpotId: string | null;
  /** The selected plant's current spot, in room metres. */
  current: { x_m: number; y_m: number } | null;
}

type Ctx = Pick<
  CanvasRenderingContext2D,
  | 'beginPath' | 'moveTo' | 'lineTo' | 'closePath' | 'arc' | 'rect' | 'fill' | 'stroke' | 'fillRect' | 'fillText'
  | 'setLineDash' | 'save' | 'restore'
> & { fillStyle: string | CanvasGradient | CanvasPattern; strokeStyle: string | CanvasGradient | CanvasPattern; lineWidth: number; font: string; textAlign: CanvasTextAlign; textBaseline: CanvasTextBaseline; lineCap: CanvasLineCap };

const WALLS: Wall[] = ['A', 'B', 'C', 'D'];

/** Draws the room plan and the spots. Every position comes from roomToScreen (geometry/frame.ts). */
export function drawScene(ctx: Ctx, scene: Scene, width: number, height: number): void {
  const { room, scale, pad, colors } = scene;
  const at = (x: number, y: number): [number, number] => roomToScreen(room, x, y, scale, pad) as [number, number];
  ctx.fillStyle = colors.card;
  ctx.fillRect(0, 0, width, height);

  // Room outline and wall names (with the compass direction they face).
  const [x0, y0] = at(0, room.depth_m);
  const [x1, y1] = at(room.width_m, 0);
  ctx.strokeStyle = colors.text;
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.rect(x0, y0, x1 - x0, y1 - y0);
  ctx.stroke();
  ctx.fillStyle = colors.hint;
  ctx.font = '11px system-ui, sans-serif';
  for (const wall of WALLS) {
    const [px, py, align, base]: [number, number, CanvasTextAlign, CanvasTextBaseline] =
      wall === 'A' ? [(x0 + x1) / 2, y0 - 4, 'center', 'bottom']
      : wall === 'C' ? [(x0 + x1) / 2, y1 + 4, 'center', 'top']
      : wall === 'B' ? [x1 - 4, (y0 + y1) / 2, 'right', 'middle']
      : [x0 + 4, (y0 + y1) / 2, 'left', 'middle'];
    ctx.textAlign = align;
    ctx.textBaseline = base;
    ctx.fillText(wallLabel(room.rotation_deg, wall), px, py);
  }

  // Windows: a thick bar on the wall.
  ctx.strokeStyle = colors.accent;
  ctx.lineWidth = 6;
  ctx.lineCap = 'butt';
  for (const win of room.windows) {
    const span = windowSpan(room, win);
    const [sx, sy] = at(span.start[0], span.start[1]);
    const [ex, ey] = at(span.end[0], span.end[1]);
    ctx.beginPath();
    ctx.moveTo(sx, sy);
    ctx.lineTo(ex, ey);
    ctx.stroke();
  }

  // Spots: square = on the sill, circle = along the wall, diamond = at a plant; the bin number inside.
  for (const m of scene.markers) {
    const r = scene.radius;
    ctx.fillStyle = binFill(m.bin);
    ctx.strokeStyle = colors.text;
    ctx.lineWidth = m.spot.spot_id === scene.selectedSpotId ? 3 : 1.5;
    ctx.beginPath();
    if (m.spot.kind === 'sill') ctx.rect(m.px - r, m.py - r, 2 * r, 2 * r);
    else if (m.spot.kind === 'wall_band') ctx.arc(m.px, m.py, r, 0, 2 * Math.PI);
    else {
      ctx.moveTo(m.px, m.py - r * 1.2);
      ctx.lineTo(m.px + r * 1.2, m.py);
      ctx.lineTo(m.px, m.py + r * 1.2);
      ctx.lineTo(m.px - r * 1.2, m.py);
      ctx.closePath();
    }
    ctx.fill();
    ctx.stroke();
    if (m.spot.suitable) {
      // A ring around the spots that suit the selected plant.
      ctx.strokeStyle = colors.accent;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.arc(m.px, m.py, r + 5, 0, 2 * Math.PI);
      ctx.stroke();
    }
    if (r >= 9) {
      ctx.fillStyle = textOn(binFill(m.bin));
      ctx.font = `bold ${Math.round(r)}px system-ui, sans-serif`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(String(m.bin), m.px, m.py);
    }
  }

  // The selected plant's current spot: a cross with the word "now".
  if (scene.current) {
    const [cx, cy] = at(scene.current.x_m, scene.current.y_m);
    ctx.strokeStyle = colors.text;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(cx - 9, cy - 9);
    ctx.lineTo(cx + 9, cy + 9);
    ctx.moveTo(cx + 9, cy - 9);
    ctx.lineTo(cx - 9, cy + 9);
    ctx.stroke();
    ctx.fillStyle = colors.text;
    ctx.font = 'bold 11px system-ui, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.fillText(t('heat.now'), cx, cy + 11);
  }
}
