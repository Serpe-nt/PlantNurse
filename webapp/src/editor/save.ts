import { savePlacements, saveRoom } from './api';
import { geometryChanged, placementsChanged, placementsFirst, saveBody, type RoomDraft } from './model';
import type { RoomOut } from './types';

/**
 * Save the edits: the room geometry with its windows (with the revision the screen showed) and the
 * plants' placements (a second write). A shrinking room saves the placements first, so the plants are
 * moved in before the floor under them goes. onSaved sees the room after each step, so a failure in the
 * second step still leaves the screen on the first step's result.
 */
export async function saveEdits(draft: RoomDraft, base: RoomOut, onSaved: (room: RoomOut) => void): Promise<RoomOut> {
  let current = base;
  const room = async (): Promise<void> => {
    if (!geometryChanged(draft, current)) return;
    current = await saveRoom(base.room_id, saveBody(draft, current.revision));
    onSaved(current);
  };
  const plants = async (): Promise<void> => {
    const entries = placementsChanged(draft, current);
    if (entries.length === 0) return;
    current = await savePlacements(base.room_id, entries);
    onSaved(current);
  };
  if (placementsFirst(draft, base)) {
    await plants();
    await room();
  } else {
    await room();
    await plants();
  }
  return current;
}
