import type { JSX } from 'preact';
import { useEffect, useMemo, useRef, useState } from 'preact/hooks';
import { ApiError, ConflictError, describeError } from '../../api/client';
import { getMe, useResource, type MeOut } from '../../api';
import { DraftStore, defaultBackends, type DraftRecord } from '../../drafts/store';
import { getRoom } from '../../editor/api';
import { commit, start, undo } from '../../editor/history';
import { RoomCanvas, type Selection } from '../../editor/RoomCanvas';
import { Choice } from '../../editor/Choice';
import { fitMessage, validationMessage } from '../../editor/messages';
import {
  draftOf,
  isDirty,
  newWindow,
  rebase,
  type PlantDraft,
  type RoomDraft,
  type WindowDraft,
} from '../../editor/model';
import { saveEdits } from '../../editor/save';
import { PlantSheet, RoomSheet, WindowSheet } from '../../editor/sheets';
import type { RoomOut } from '../../editor/types';
import { firstProblem } from '../../editor/validate';
import { checkWindows, compassText, WALLS, wallLabel } from '../../geometry/frame';
import { hasRoute, type RouteProps } from '../../routes';
import { useMainButton } from '../../shell/buttons';
import { plural } from '../../shell/format';
import { haptic } from '../../shell/haptics';
import { Link } from '../../shell/router';
import { useNoVerticalSwipes } from '../../shell/swipes';
import { ListRow } from '../../ui/ListRow';
import { Sheet } from '../../ui/Sheet';
import { EmptyState, ErrorState, Loading } from '../../ui/States';
import { IDENTITY } from '../../editor/viewport';
import '../../editor/editor.css';

const isRoomDraft = (data: unknown): data is RoomDraft => {
  const d = data as Partial<RoomDraft> | null;
  return (
    typeof d === 'object' &&
    d !== null &&
    typeof d.name === 'string' &&
    typeof d.width_m === 'number' &&
    typeof d.depth_m === 'number' &&
    typeof d.height_m === 'number' &&
    typeof d.rotation_deg === 'number' &&
    Array.isArray(d.windows) &&
    Array.isArray(d.plants)
  );
};

// The light map is another screen's route (the heatmap); the link shows only while that route exists.
// Outdoor rooms never reach the code below (they show the per-plant spot list), so only indoor rooms get it.
const HEATMAP_ROUTE = '/rooms/:id/heatmap';

export function RoomEditor({ params }: RouteProps): JSX.Element {
  // Vertical swipes would close the app mid-drag: off while the editor is open, on again when it closes.
  useNoVerticalSwipes();
  const roomId = Number(params.id);
  const valid = Number.isInteger(roomId) && roomId > 0;
  const me = useResource(getMe);
  const room = useResource(() => (valid ? getRoom(roomId) : Promise.reject(new ApiError('not_found', 'Not found.', 404))), [roomId]);
  if (!valid) return <EmptyState title="No such room" />;
  if (me.data && room.data) return <Editor key={room.data.room_id} me={me.data} initial={room.data} />;
  const failed = room.status === 'error' ? room : me.status === 'error' ? me : null;
  return (
    <main>
      {failed ? <ErrorState error={failed.error} onRetry={failed.reload} /> : <Loading />}
    </main>
  );
}

function when(iso: string, zone: string): string {
  try {
    return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short', timeZone: zone }).format(new Date(iso));
  } catch {
    return iso;
  }
}

interface EditorProps {
  me: MeOut;
  initial: RoomOut;
}

function Editor({ me, initial }: EditorProps): JSX.Element {
  const editable = me.is_admin && initial.kind === 'indoor';
  const [base, setBase] = useState(initial);
  const [hist, setHist] = useState(() => start(draftOf(initial)));
  const [live, setLive] = useState<RoomDraft | null>(null);
  const liveRef = useRef<RoomDraft | null>(null); // the drag's latest room, readable by the pointer-up that ends it
  const [view, setView] = useState(IDENTITY);
  const [selection, setSelection] = useState<Selection>(null);
  const [roomSheet, setRoomSheet] = useState(false);
  const [addSheet, setAddSheet] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ error: boolean; text: string } | null>(null);
  const [conflict, setConflict] = useState<RoomOut | null>(null);
  const [restore, setRestore] = useState<DraftRecord<RoomDraft> | null>(null);
  const [draftsReady, setDraftsReady] = useState(!editable);
  const store = useMemo(
    () => new DraftStore<RoomDraft>(defaultBackends(), me.member.member_id, initial.room_id, isRoomDraft),
    [me.member.member_id, initial.room_id],
  );

  const draft = live ?? hist.present;
  const dirty = isDirty(draft, base);
  const problem = firstProblem(draft);
  const change = (next: RoomDraft, tag?: string): void => setHist((h) => commit(h, next, tag ?? null));

  // On opening: is there an unsaved draft of this room from an earlier session?
  useEffect(() => {
    if (!editable) return;
    let live = true;
    void store.latest().then((record) => {
      if (!live) return;
      if (record && isDirty(record.data, initial)) setRestore(record);
      else {
        if (record) void store.clear();
        setDraftsReady(true);
      }
    });
    return () => {
      live = false;
    };
  }, [store, editable, initial]);

  // Every change is written to storage, except while the restore question is open: the stored draft
  // is what that question is about.
  useEffect(() => {
    if (!draftsReady) return;
    if (isDirty(hist.present, base)) void store.save(base.revision, hist.present);
    else void store.clear();
  }, [hist.present, base, draftsReady, store]);

  const doRestore = (): void => {
    if (!restore) return;
    setHist(commit(start(draftOf(base)), rebase(restore.data, base)));
    setRestore(null);
    setDraftsReady(true);
  };
  const discardDraft = (): void => {
    void store.clear();
    setRestore(null);
    setDraftsReady(true);
  };

  const save = async (): Promise<void> => {
    if (busy || problem || !dirty) return;
    setBusy(true);
    setNotice(null);
    try {
      const saved = await saveEdits(draft, base, setBase);
      setBase(saved);
      setHist(start(draftOf(saved)));
      setSelection(null);
      await store.clear();
      haptic.success();
      setNotice({ error: false, text: 'Saved.' });
    } catch (error) {
      haptic.error();
      if (error instanceof ConflictError) {
        setConflict(error.current as RoomOut);
        setNotice({ error: true, text: 'Someone else changed this room. Your edits are kept.' });
      } else {
        // A 401 lands here too: nothing is cleared, so the draft survives until a save succeeds.
        setNotice({ error: true, text: validationMessage(error) ?? describeError(error) });
      }
    } finally {
      setBusy(false);
    }
  };

  const takeTheirs = (): void => {
    if (!conflict) return;
    setBase(conflict);
    setHist(start(draftOf(conflict)));
    void store.clear();
    setConflict(null);
    setNotice(null);
  };
  const keepMine = (): void => {
    if (!conflict) return;
    setHist((h) => commit(start(draftOf(conflict)), rebase(h.present, conflict)));
    setBase(conflict);
    setConflict(null);
    setNotice(null);
  };

  useMainButton(editable && dirty ? { text: 'Save', onClick: () => void save(), disabled: busy || problem !== null, loading: busy } : null);

  if (initial.kind === 'outdoor') {
    return (
      <main>
        <h1>{initial.name}</h1>
        <p class="hint">An outdoor spot is set up plant by plant: which way it faces, the slab above and the railing.</p>
        <div class="list">
          {draft.plants.map((p) => (
            <ListRow key={p.plant_id} title={p.nickname} subtitle={`Faces ${compassText(initial.rotation_deg)}`} href={`/plants/${p.plant_id}/outdoor`} trailing="›" />
          ))}
        </div>
        <p><Link href="/rooms" class="back-link">All rooms</Link></p>
      </main>
    );
  }

  const selectedWindow = selection?.kind === 'window' ? draft.windows.find((w) => w.key === selection.key) : undefined;
  const selectedPlant = selection?.kind === 'plant' ? draft.plants.find((p) => String(p.plant_id) === selection.key) : undefined;
  const fit = checkWindows(draft, draft.windows);
  const windowError = fit && selectedWindow && draft.windows[fit.index]?.key === selectedWindow.key ? fitMessage(fit) : null;
  const baseOf = (p: PlantDraft): number | null => {
    const before = base.plants.find((q) => q.plant.plant_id === p.plant_id);
    return before && before.height_preset === p.height_preset && before.height_is_estimate === p.height_is_estimate
      ? before.canopy_height_m
      : null;
  };

  const addWindow = (wall: WindowDraft['wall']): void => {
    const created = newWindow(draft, draft.windows, wall);
    setAddSheet(false);
    if (!created) {
      setNotice({ error: true, text: `There is no free place on wall ${wall}.` });
      return;
    }
    change({ ...draft, windows: [...draft.windows, created] });
    setSelection({ kind: 'window', key: created.key });
  };

  return (
    <main class="editor">
      <div class="editor-header">
        <h1>{draft.name || 'Room'}</h1>
        <span class="role">{editable ? 'Admin' : 'View only'}</span>
      </div>

      {restore && (
        <div class="banner" role="alert">
          <p>
            Restore unsaved changes from {when(restore.saved_at, me.time_zone)}?
          </p>
          {restore.start_revision !== base.revision && (
            <p>
              This room was changed on the server after you started these edits (revision {restore.start_revision}, now {base.revision}). Restoring keeps
              your edits and replaces the server's geometry.
            </p>
          )}
          <div class="banner-buttons">
            <button type="button" class="button" onClick={doRestore}>
              {restore.start_revision !== base.revision ? 'Restore anyway' : 'Restore'}
            </button>
            <button type="button" class="button secondary" onClick={discardDraft}>
              Discard
            </button>
          </div>
        </div>
      )}

      {conflict && (
        <div class="banner" role="alert">
          <p>This room is now at revision {conflict.revision}. Choose what to keep.</p>
          <div class="banner-buttons">
            <button type="button" class="button" onClick={keepMine}>
              Keep my edits on top
            </button>
            <button type="button" class="button secondary" onClick={takeTheirs}>
              Use their version
            </button>
          </div>
        </div>
      )}

      {editable && (
        <div class="toolbar">
          <button type="button" class="button secondary" disabled={hist.past.length === 0} onClick={() => setHist(undo)}>
            Undo
          </button>
          <button type="button" class="button secondary" onClick={() => setAddSheet(true)}>
            Add window
          </button>
          <button type="button" class="button secondary" onClick={() => setRoomSheet(true)}>
            Room…
          </button>
        </div>
      )}

      <RoomCanvas
        room={draft}
        editable={editable}
        selection={selection}
        onSelect={setSelection}
        onDrag={(next) => {
          liveRef.current = next;
          setLive(next);
        }}
        onDragEnd={() => {
          if (liveRef.current) change(liveRef.current);
          liveRef.current = null;
          setLive(null);
        }}
        view={view}
        onView={setView}
      />
      <p class="hint">
        {draft.width_m} × {draft.depth_m} m, ceiling {draft.height_m} m. Wall A faces {compassText(draft.rotation_deg)}.
      </p>

      {problem && editable && (
        <p class="error" role="alert">
          {problem}
        </p>
      )}
      {notice && (
        <p class={notice.error ? 'error' : 'ok'} role={notice.error ? 'alert' : 'status'}>
          {notice.text}
        </p>
      )}
      {editable && (
        <button type="button" class="button wide" disabled={!dirty || busy || problem !== null} onClick={() => void save()}>
          {busy ? 'Saving…' : 'Save'}
        </button>
      )}

      <h2 class="section">Windows ({draft.windows.length})</h2>
      <div class="list">
        {draft.windows.length === 0 && <div class="row"><span class="row-subtitle">No windows yet.</span></div>}
        {draft.windows.map((w) => (
          <ListRow
            key={w.key}
            title={`Window ${wallLabel(draft.rotation_deg, w.wall)}`}
            subtitle={`${w.width_m} m wide, ${w.offset_m} m from the corner, sill ${w.sill_m} m`}
            onClick={editable ? () => setSelection({ kind: 'window', key: w.key }) : undefined}
            trailing={editable ? '›' : undefined}
          />
        ))}
      </div>

      <h2 class="section">Plants ({plural(draft.plants.length, 'plant')})</h2>
      <div class="list">
        {draft.plants.length === 0 && <div class="row"><span class="row-subtitle">No plants in this room.</span></div>}
        {draft.plants.map((p) => (
          <ListRow
            key={p.plant_id}
            title={p.nickname}
            subtitle={plantLine(p, p.height_preset !== 'exact' && baseOf(p) === null)}
            onClick={editable ? () => setSelection({ kind: 'plant', key: String(p.plant_id) }) : undefined}
            trailing={editable ? '›' : undefined}
          />
        ))}
      </div>
      {hasRoute(HEATMAP_ROUTE) && (
        <div class="list">
          <ListRow title="Light map" subtitle="Where the light falls in this room" href={`/rooms/${base.room_id}/heatmap`} trailing="›" />
        </div>
      )}
      <p><Link href="/rooms" class="back-link">All rooms</Link></p>

      {editable && roomSheet && <RoomSheet room={draft} onChange={change} onClose={() => setRoomSheet(false)} />}
      {editable && selectedWindow && (
        <WindowSheet
          room={draft}
          win={selectedWindow}
          error={windowError}
          onChange={change}
          onDelete={() => {
            change({ ...draft, windows: draft.windows.filter((w) => w.key !== selectedWindow.key) });
            setSelection(null);
          }}
          onClose={() => setSelection(null)}
        />
      )}
      {editable && selectedPlant && (
        <PlantSheet room={draft} plant={selectedPlant} savedHeight={baseOf(selectedPlant)} onChange={change} onClose={() => setSelection(null)} />
      )}
      {editable && (
        <Sheet open={addSheet} title="Add a window" onClose={() => setAddSheet(false)}>
          <div class="sheet-body">
            <Choice
              label="On which wall?"
              value={null}
              options={WALLS.map((wall) => ({ value: wall, label: wallLabel(draft.rotation_deg, wall) }))}
              onChange={addWindow}
            />
          </div>
        </Sheet>
      )}
    </main>
  );
}

/**
 * "x 1.00, y 2.50 m · height about 0.8 m, estimated". When the member picked a preset that is not saved
 * yet (`presetPending`) the old number would be wrong, so the line says what the sheet says.
 */
export function plantLine(p: PlantDraft, presetPending = false): string {
  const place = p.x_m === null || p.y_m === null ? 'position not set' : `x ${p.x_m} m, y ${p.y_m} m`;
  const height = presetPending
    ? `height ${p.height_preset}, set from the preset when you save`
    : p.height_preset === 'exact' || p.height_source === 'entered'
      ? `height ${p.canopy_height_m} m`
      : p.height_is_estimate
        ? `height about ${p.canopy_height_m} m, estimated`
        : `height ${p.height_preset}, ${p.canopy_height_m} m`;
  const width = p.width_is_estimate ? `width about ${p.canopy_width_m ?? 0.3} m, estimated` : `width ${p.canopy_width_m} m`;
  return `${place} · ${height} · ${width}`;
}
