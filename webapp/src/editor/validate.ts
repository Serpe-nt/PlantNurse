import { checkWindows, mm } from '../geometry/frame';
import { t } from '../i18n';
import { fitMessage } from './messages';
import type { RoomDraft } from './model';

const MAX_SIZE_MM = 1_000_000; // a room of 1 km is nonsense; this also keeps 1e308 out of JSON, where it turns to null

/** The first reason the room cannot be saved as it stands, in words, or null. The server checks again. */
export function firstProblem(room: RoomDraft): string | null {
  if (!room.name.trim()) return t('ed.needName');
  for (const size of [room.width_m, room.depth_m, room.height_m]) {
    if (!Number.isFinite(mm(size)) || mm(size) > MAX_SIZE_MM) return t('ed.sizeTooLarge');
    if (mm(size) <= 0) return t('ed.needSize');
  }
  const fit = checkWindows(room, room.windows);
  if (fit) return fitMessage(fit);
  for (const plant of room.plants) {
    if (plant.x_m === null || plant.y_m === null) continue;
    if (mm(plant.x_m) < 0 || mm(plant.x_m) > mm(room.width_m) || mm(plant.y_m) < 0 || mm(plant.y_m) > mm(room.depth_m)) {
      return t('ed.plantOutside', { name: plant.nickname });
    }
    if (plant.height_preset === 'exact' && mm(plant.canopy_height_m) > mm(room.height_m)) {
      return t('ed.plantTaller', { name: plant.nickname });
    }
    // The server wants an exact height and a given canopy width above zero (web-api.md 10.9).
    if (plant.height_preset === 'exact' && mm(plant.canopy_height_m) <= 0) {
      return t('ed.plantNeedHeight', { name: plant.nickname });
    }
    if (!plant.width_is_estimate && plant.canopy_width_m !== null && mm(plant.canopy_width_m) <= 0) {
      return t('ed.plantNeedWidth', { name: plant.nickname });
    }
  }
  return null;
}
