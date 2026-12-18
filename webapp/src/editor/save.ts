import { savePlacements, saveRoom } from './api';
import { adoptIds, geometryChanged, grownOnly, mixedResize, placementsChanged, placementsFirst, saveBody, type RoomDraft } from './model';
import type { RoomOut } from './types';

/**
 * Save the edits: the room geometry with its windows (with the revision the screen showed) and the
 * plants' placements (a second write). A shrinking room saves the placements first, so the plants are
 * moved in before the floor under them goes. An edit that grows one dimension and shrinks another is
 * saved in three writes (room grown, placements, room final), since each write is checked against the
 * stored room. Only the plants this member moved since `base` are sent, so another member's move to
 * a plant this member never touched is not written back. onSaved sees the room after each step, so a
 * failure in a later step still leaves the screen on the earlier step's result.
 */
export async function saveEdits(draft: RoomDraft, base: RoomOut, onSaved: (room: RoomOut) => void): Promise<RoomOut> {
  let current = base;
  const room = async (edit: RoomDraft = draft): Promise<void> => {
    if (!geometryChanged(edit, current)) return;
    current = await saveRoom(base.room_id, saveBody(edit, current.revision));
    onSaved(current);
  };
  const plants = async (): Promise<void> => {
    const entries = placementsChanged(draft, base);
    if (entries.length === 0) return;
    current = await savePlacements(base.room_id, entries);
    onSaved(current);
  };
  if (mixedResize(draft, base)) {
    await room(grownOnly(draft, base));
    await plants();
    // The first write gave the new windows their ids; sending them as new again would double them.
    await room(adoptIds(draft, current));
  } else if (placementsFirst(draft, base)) {
    await plants();
    await room();
  } else {
    await room();
    await plants();
  }
  return current;
}
