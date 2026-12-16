import { wallLabel } from '../../geometry/frame';
import { SPOT_NAME } from '../../charts/heatmap';
import { unitDli } from '../../care/labels';
import { num } from '../../charts/scale';
import type { HeatmapOut, HeatmapSpotOut } from '../../care/types';
import { t } from '../../i18n';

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
  const plantName = spot.plant_id !== null ? plantNames.get(spot.plant_id) : undefined;
  const where =
    spot.kind === 'sill'
      ? win && room
        ? t('spot.onSillWindow', { wall: wallLabel(room.rotation_deg, win.wall) })
        : t('spot.onSill')
      : spot.kind === 'plant'
        ? plantName !== undefined
          ? t('spot.plantNamed', { name: plantName, n: num(spot.height_m) })
          : t('spot.plantUnnamed', { n: num(spot.height_m) })
        : t('spot.alongWall', { n: num(spot.height_m), band: SPOT_NAME.wall_band });
  const bin = spot.bins[month - 1] ?? 0;
  const legend = data.legend.find((b) => b.index === bin);
  const suits =
    spot.suitable === null
      ? ''
      : '. ' +
        (spot.suitable
          ? pickedName !== null ? t('spot.suitsNamed', { name: pickedName }) : t('spot.suitsPlant')
          : pickedName !== null ? t('spot.notSuitsNamed', { name: pickedName }) : t('spot.notSuitsPlant'));
  return t('spot.line', {
    where,
    dli: num(spot.dli_level[month - 1] ?? 0),
    unit: unitDli(),
    bin: legend ? `${bin}: ${legend.label}` : String(bin),
    hours: num(spot.sun_hours[month - 1] ?? 0),
    suits,
  });
}
