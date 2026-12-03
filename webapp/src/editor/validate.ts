import { checkWindows, mm } from '../geometry/frame';
import { fitMessage } from './messages';
import type { RoomDraft } from './model';

/** The first reason the room cannot be saved as it stands, in words, or null. The server checks again. */
export function firstProblem(room: RoomDraft): string | null {
  if (!room.name.trim()) return 'The room needs a name.';
  for (const size of [room.width_m, room.depth_m, room.height_m]) {
    if (mm(size) <= 0) return 'The room needs a width, a depth and a height.';
  }
  const fit = checkWindows(room, room.windows);
  if (fit) return fitMessage(fit);
  for (const plant of room.plants) {
    if (plant.x_m === null || plant.y_m === null) continue;
    if (mm(plant.x_m) < 0 || mm(plant.x_m) > mm(room.width_m) || mm(plant.y_m) < 0 || mm(plant.y_m) > mm(room.depth_m)) {
      return `${plant.nickname} is outside the floor.`;
    }
    if (plant.height_preset === 'exact' && mm(plant.canopy_height_m) > mm(room.height_m)) {
      return `${plant.nickname} is taller than the room.`;
    }
  }
  return null;
}
