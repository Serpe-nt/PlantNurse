import { wallLabel } from '../../geometry/frame';
import { SPOT_NAME } from '../../charts/heatmap';
import { UNIT } from '../../care/labels';
import { num } from '../../charts/scale';
import type { HeatmapOut, HeatmapSpotOut } from '../../care/types';

export interface RoomWindows {
  rotation_deg: number;
  windows: { window_id: number; wall: 'A' | 'B' | 'C' | 'D' }[];
}

/** One spot in words: where, the light for the month, the legend bin, and whether it suits the picked plant. */
export function describeSpot(
  spot: HeatmapSpotOut,
  month: number,
  data: Pick<HeatmapOut, 'legend'>,
  room: RoomWindows | null,
  plantNames: ReadonlyMap<number, string>,
  pickedName: string | null,
): string {
  const win = spot.window_id !== null ? room?.windows.find((w) => w.window_id === spot.window_id) : undefined;
  const where =
    spot.kind === 'sill'
      ? `On the sill${win && room ? ` of the window on wall ${wallLabel(room.rotation_deg, win.wall)}` : ''}`
      : spot.kind === 'plant'
        ? `Where ${spot.plant_id !== null ? (plantNames.get(spot.plant_id) ?? 'a plant') : 'a plant'} stands, canopy ${num(spot.height_m)} m`
        : `Along the wall, canopy ${num(spot.height_m)} m (${SPOT_NAME.wall_band})`;
  const bin = spot.bins[month - 1] ?? 0;
  const legend = data.legend.find((b) => b.index === bin);
  const suits = spot.suitable === null ? '' : spot.suitable ? `. Suits ${pickedName ?? 'the plant'}` : `. Does not suit ${pickedName ?? 'the plant'}`;
  return `${where}: ${num(spot.dli_level[month - 1] ?? 0)} ${UNIT} (${legend ? `${bin}: ${legend.label}` : String(bin)}), ${num(spot.sun_hours[month - 1] ?? 0)} h direct sun${suits}`;
}
